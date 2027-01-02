from concurrent.futures import ThreadPoolExecutor
import glob
from unittest.mock import patch

import pytest

from ukrdc_cupid.core.parse import xml_validate
from ukrdc_cupid.core.parse.xml_validate import (
    SUPPORTED_VERSIONS,
    clear_schema_cache,
    get_validator,
    load_schema,
    validate_rda_xml_string,
)


def test_transplant_validation():
    # As the source of big headaches elsewhere putting some tests here
    v4_00_transplant_xml = """<ukrdc:PatientRecord xmlns:ukrdc="http://www.rixg.org.uk/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
    <SendingFacility channelName="UKRDCSampleExtract" schemaVersion="4.0.0" time="2022-07-21T09:00:00">ABC123</SendingFacility>
    <SendingExtract>UKRDC</SendingExtract>
        <Patient>
            <PatientNumbers>
                <PatientNumber>
                    <Number>AAA111B</Number>
                    <Organization>LOCALHOSP</Organization>
                    <NumberType>MRN</NumberType>
                </PatientNumber>
                <PatientNumber>
                    <Number>1111111111</Number>
                    <Organization>NHS</Organization>
                    <NumberType>NI</NumberType>
                </PatientNumber>
            </PatientNumbers>
            <Names>
                <Name use="L">
                    <Prefix>Mr</Prefix>
                    <Family>Surname</Family>
                    <Given>Forename</Given>
                </Name>
            </Names>
            <BirthTime>2006-05-04T18:13:51.0</BirthTime>
            <Gender>1</Gender>
        </Patient>
        <Procedures>
            <Transplant>
                <ProcedureType>
                    <CodingStandard>SNOMED</CodingStandard>
                    <Code>19647005</Code>
                    <Description>PEX</Description>
                </ProcedureType>
                <ProcedureTime>2006-05-04T18:13:51.0</ProcedureTime>
                <EnteredBy>
                    <CodingStandard>ODS</CodingStandard>
                    <Code>ABC123</Code>
                    <Description>Dr Foster</Description>
                </EnteredBy>
                <EnteredAt>
                    <CodingStandard>RR1+</CodingStandard>
                    <Code>ABC123</Code>
                    <Description>Test Hospital</Description>
                </EnteredAt>
                <UpdatedOn>2006-05-04T18:13:51.0</UpdatedOn>
                <ExternalId>1222333444</ExternalId>
                <DonorType>DBD</DonorType>
                <DateRegistered>2006-01-04</DateRegistered>
                <FailureDate>2006-05-04</FailureDate>
                <ColdIschaemicTime>90</ColdIschaemicTime>
                <HLAMismatchA>0</HLAMismatchA>
                <HLAMismatchB>1</HLAMismatchB>
                <HLAMismatchC>2</HLAMismatchC>
            </Transplant>
        </Procedures>
    </ukrdc:PatientRecord>"""

    errors = validate_rda_xml_string(v4_00_transplant_xml, schema_version="4.0.0")
    assert not errors


def test_check_tests():
    """We need to ensure that cupid is always supporting the most recent
    version of the xsd schema.
    """

    # Grab all XML files in the tests directory and subdirectories
    # xml_files = glob.glob("tests/**/*.xml", recursive=True)
    xml_files = glob.glob("tests/xml_files/store_tests/*.xml")

    # Assuming you have a list of XML files, replace 'xml_files' with the actual list
    xml_strings = [open(xml_file).read() for xml_file in xml_files]

    # Select the maximum version from SUPPORTED_VERSIONS
    most_recent_version = max(SUPPORTED_VERSIONS)

    # Validate each XML string against the most recent supported version of the dataset
    clean = True
    for xml_file, xml_string in zip(xml_files, xml_strings):
        errors = validate_rda_xml_string(xml_string, schema_version=most_recent_version)

        # print errors if there are any
        if errors:
            for line, error in errors.items():
                print(xml_file)
                print(f"{line} - {error}")
                clean = False

    assert clean


def test_schema_validator_is_cached_per_version():
    clear_schema_cache()
    version = max(SUPPORTED_VERSIONS)

    with patch.object(
        xml_validate.etree, "XMLSchema", wraps=xml_validate.etree.XMLSchema
    ) as mock_schema:
        schema_a, path_a = load_schema(version)
        schema_b, path_b = load_schema(version)
        validator = get_validator(version)

    assert schema_a is schema_b
    assert validator is schema_a
    assert path_a == path_b
    assert mock_schema.call_count == 1

    # Clearing the cache forces a fresh schema compile
    clear_schema_cache()
    with patch.object(
        xml_validate.etree, "XMLSchema", wraps=xml_validate.etree.XMLSchema
    ) as mock_schema:
        schema_c, _ = load_schema(version)

    assert schema_c is not schema_a
    assert mock_schema.call_count == 1


def test_unsupported_schema_version_raises_value_error():
    with pytest.raises(ValueError, match="Unsupported schema version"):
        load_schema("9.9.9")


def test_cached_validator_is_thread_safe_for_valid_and_invalid_xml():
    version = max(SUPPORTED_VERSIONS)
    with open("tests/xml_files/store_tests/test_0.xml", encoding="utf-8") as handle:
        valid_xml = handle.read()
    invalid_xml = valid_xml.replace("<Gender>", "<InvalidElement>").replace(
        "</Gender>", "</InvalidElement>"
    )

    clear_schema_cache()
    # Warm the cache first, then hammer the shared XMLSchema concurrently
    assert validate_rda_xml_string(valid_xml, schema_version=version) is None

    def run_one(index: int):
        xml = invalid_xml if index % 2 else valid_xml
        return index % 2, validate_rda_xml_string(xml, schema_version=version)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run_one, range(80)))

    for is_invalid, errors in results:
        if is_invalid:
            assert errors is not None and len(errors) > 0
            assert any("InvalidElement" in msg for msg in errors.values())
        else:
            assert errors is None
