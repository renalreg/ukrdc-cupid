"""
Functions to be called in the validation step.
These will be made available by the api and callable as its own step. This will enable the validity of the xml to be checked prior to any attempt to load and store it (a much more resource heavy process).

Note that the RDA schema versioning is one behind that of the UKRR Dataset
"""

from functools import lru_cache
import os
import shutil
import threading
from typing import Tuple, Union

from git import Repo
from lxml import etree  # nosec B410
from platformdirs import user_data_dir
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# TODO: I think this bit of code could be generalised so that new versions of the schema
# can be supported automatically just by loading them from the enviroment variables
class Settings(BaseSettings):
    """Load the enviroment variable

    Args:
        BaseSettings (_type_): _description_
    """

    appdata_dir: str = Field(env="APPDATA_DIR", default=user_data_dir())  # type: ignore
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )

    schema_repo: str = Field(
        default="https://github.com/renalreg/resources.git",
        validation_alias="SCHEMA_REPO",
    )

    v3_3_0_commit: str = Field(
        default="7095add5ea07369dedbd499fa4662f3f72754d31",
        validation_alias="V3_3_0_COMMIT",
    )

    v3_3_1_commit: str = Field(
        default="d5a23051fbf194c462a4c90ba5ac2f44049f88bd",
        validation_alias="V3_3_1_COMMIT",
    )

    v3_4_5_commit: str = Field(
        default="14fa420a971e16306de3e00cd1fc51b6e344c596",
        validation_alias="V3_4_5_COMMIT",
    )

    v4_0_0_commit: str = Field(
        default="046b25021c52ebeaff1d878a01aa8ec56c4667ed",
        validation_alias="V4_0_0_COMMIT",
    )

    v4_1_0_commit: str = Field(
        default="ce0f8618a0712c86e895f302d99bfda94a2787c4",
        validation_alias="V4_1_0_COMMIT",
    )

    v4_2_0_commit: str = Field(
        default="1302c015aebfac25bc462c8d20c0aa31df810b5e",
        validation_alias="V4_2_0_COMMIT",
    )

    v4_3_0_commit: str = Field(
        default="15f55c36c45a86608bcde3d96f9ec26a1b9e3b8c",
        validation_alias="V4_3_0_COMMIT",
    )


env_variables = Settings()

SUPPORTED_VERSIONS = ["3.3.0", "3.3.1", "3.4.5", "4.0.0", "4.1.0", "4.2.0", "4.3.0"]

_schema_load_lock = threading.Lock()


def _resolve_schema_commit(schema_version: str) -> str:
    if schema_version not in SUPPORTED_VERSIONS:
        raise ValueError(f"Unsupported schema version {schema_version}")
    formatted_ver = schema_version.replace(".", "_")
    return getattr(env_variables, f"v{formatted_ver}_commit")


@lru_cache(maxsize=len(SUPPORTED_VERSIONS) * 2)
def _load_schema_entry(
    schema_version: str, appdata_dir: str, commit: str
) -> Tuple[etree.XMLSchema, str, threading.Lock]:
    formatted_ver = schema_version.replace(".", "_")
    xsd_file_path = os.path.join(
        appdata_dir,
        "ukrdc_rda_schema",
        "v" + formatted_ver,
        commit,
    )
    ukrdc_path = os.path.join(xsd_file_path, "schema", "ukrdc", "UKRDC.xsd")

    try:
        xsd_doc = etree.parse(ukrdc_path)  # nosec B320
    except OSError:
        download_ukrdc_schema(xsd_file_path, schema_version=schema_version)
        xsd_doc = etree.parse(ukrdc_path)  # nosec B320

    return etree.XMLSchema(xsd_doc), xsd_file_path, threading.Lock()


def _get_cached_schema_entry(
    schema_version: str,
) -> Tuple[etree.XMLSchema, str, threading.Lock]:
    commit = _resolve_schema_commit(schema_version)
    with _schema_load_lock:
        return _load_schema_entry(schema_version, env_variables.appdata_dir, commit)


def clear_schema_cache() -> None:
    """Clear the in-memory XMLSchema validator cache."""
    with _schema_load_lock:
        _load_schema_entry.cache_clear()


def download_ukrdc_schema(filepath: str, schema_version: str) -> None:
    """
    Downloads the specified schema version from the GitHub repository. A specific commit id is mapped to each supported version of the schema this is loaded via the environment variables.


    Args:
        filepath (str): Directory to download to.
        schema_version (int): Major release number of the schema.

    Note:
        The schema are pinned to specific commits on the resources repo.
    """

    if schema_version in SUPPORTED_VERSIONS:
        version = "v" + schema_version.replace(".", "_")
        commit = getattr(env_variables, f"{version}_commit")
    else:
        raise ValueError(f"Unsupported schema version {schema_version}")

    print(commit)

    repo_dir = os.path.join(filepath, "temp_files")

    repo = Repo.clone_from(env_variables.schema_repo, repo_dir)
    repo.git.checkout(commit)

    # checkout desired commit, copy schema and clean up
    shutil.copytree(os.path.join(repo_dir, "schema"), os.path.join(filepath, "schema"))
    shutil.rmtree(repo_dir, ignore_errors=True)


def load_schema(schema_version: str) -> Tuple[etree.XMLSchema, str]:
    """
    Locate the schema locally and load it into lxml so it can be used for validation.
    Compiled validators are cached in memory per schema version.

    Args:
        schema_version (str): Major release version of the schema being loaded.

    Returns:
        tuple: Tuple containing the XSD schema and the file path where it's located.

    Raises:
        ValueError: If an unsupported schema version is provided.
    """
    xml_schema, xsd_file_path, _ = _get_cached_schema_entry(schema_version)
    return xml_schema, xsd_file_path


def get_validator(schema_version: str) -> etree.XMLSchema:
    """Return the cached lxml XMLSchema validator for the requested schema version."""
    xml_schema, _, _ = _get_cached_schema_entry(schema_version)
    return xml_schema


def validate_rda_xml_string(
    rda_xml: str, schema_version: str = max(SUPPORTED_VERSIONS)
) -> Union[dict, None]:
    """
    Validate an RDA XML file against the UKRDC schema. It should be noted that the code assumes the enviroment variables are set up such that the minor release can be thrown away. TODO: maybe this is something to be made more explicit or changed in the future.

    Args:
        rda_xml (str): XML file as a string.
        schema_version (str): Version of the dataset to check the XML against (default is 4.0).

    Returns:
        dict or None: If validation fails, returns a dictionary of errors (None if validation passes).
    """

    # Load the XML file
    xml_doc = etree.XML(rda_xml.encode())

    # Load the cached schema and serialize validation/error_log access on this instance
    xml_schema, _, schema_lock = _get_cached_schema_entry(schema_version)

    # Initially catch errors to allow more specific processing of errors
    with schema_lock:
        try:
            xml_schema.assertValid(xml_doc)
            return None

        except etree.DocumentInvalid:
            # return errors as dictionary
            errors = {}
            ## what reason is there for not just returning the error log
            for error in xml_schema.error_log:  # type: ignore
                errors[f"line {error.line}"] = error.message

            return errors
