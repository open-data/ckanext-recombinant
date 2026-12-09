import re
from itertools import takewhile

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from typing import Any, List, Dict, Iterator, Union, Optional, Tuple

from werkzeug.datastructures import FileStorage as FlaskFileStorage
from cgi import FieldStorage

from ckan.plugins.toolkit import _, h

from ckanext.recombinant.datatypes import canonicalize
from ckanext.recombinant.errors import BadExcelData


HEADER_ROWS_V2 = 3
HEADER_ROWS_V3 = 5
HEADER_COLS_V3 = 2  # B

HORIZONTAL_COL_OFFSET = 2

SIGNAL_MATCH = re.compile(r'v(?P<version>\d+)-(?P<method>update|insert|upsert)-'
                          r'(?P<layout>horizontal|vertical)')


def read_excel(f: Union[str, FlaskFileStorage, FieldStorage],
               expected_sheet_names: List[str] = [],  # type: ignore[reportCallInDefaultInitializer] # noqa: E501
               bad_sheet_names: List[str] = [],  # type: ignore[reportCallInDefaultInitializer] # noqa: E501
               file_contents: Optional[str] = None) -> Iterator[Any]:
    """
    Return a generator that opens the excel file f (name or file object)
    and then produces ((sheet-name, org-name), row1, row2, ...)
    :param: f: file name or xlsx file object

    :return: Generator that opens the excel file f
    and then produces:
        (sheet-name, org-name, column_names, data_rows_generator)
        ...
    :rtype: generator
    """
    # type_ignore_reason: incomplete typing
    wb = load_workbook(f, read_only=True)  # type: ignore
    for sheetname in wb.sheetnames:

        # NOTE: we lowercase uploaded worksheet names in the scenario
        #       that users or Excel rename the worksheet
        _sheetname = sheetname.lower()

        if _sheetname == 'reference' or _sheetname == 'choice_helper':
            return
        if _sheetname in bad_sheet_names:
            raise BadExcelData(_('Invalid file for this data type. ' +
                                 'Sheet must be labeled "{0}", ' +
                                 'but you supplied a sheet labeled "{1}"').format(
                                 '"/"'.join(sorted(expected_sheet_names)),
                                 _sheetname))
        if _sheetname not in expected_sheet_names:
            # NOTE: some Excel extensions and Macros create fully hidden
            #       worksheets that act as a sort of database/index cache
            #       for other sheets or external services such as Geo Services.
            #       We want to skip these as those sheets will not have what we need.
            continue
        # type_ignore_reason: incomplete typing
        sheet: Worksheet = wb[sheetname]
        rowiter = sheet.rows

        # type_ignore_reason: incomplete typing
        next(rowiter)  # skip title
        next(rowiter)  # skip field labels
        #
        # NOTE: the "meta" row contains:
        #       ColA: signal
        #       ColB: owner_org (org name)
        #       ColC+: datastore field IDs
        #
        meta_row = list(takewhile(
            lambda c: c.value is not None,
            next(rowiter)
        ))
        names_row = list(meta_row)

        org_name = meta_row[1].value
        sig = meta_row[0].value
        if org_name and not str(sig).startswith('v3'):
            # v2 template
            yield (
                _sheetname,
                org_name,
                [c.value for c in names_row],
                # type_ignore_reason: incomplete typing
                _filter_bumf(rowiter, HEADER_ROWS_V2),
                'upsert')
            continue

        # split signals:
        #   1. version code (e.g. v3)
        #   2. method (update, insert, or upsert)
        #   3. template layout (horizontal or vertical)
        sig_match = re.fullmatch(SIGNAL_MATCH, str(sig))
        if not sig_match:
            raise BadExcelData(
                _("This template is out of date. "
                  "Please try copying your data into the latest "
                  "version of the template and uploading again. If this "
                  "problem continues, send your Excel file to "
                  "{support} so we may investigate.").format(
                      support=h.support_email_address()))
        version = int(sig_match.group('version'))
        exc_method = sig_match.group('method')
        template_layout = sig_match.group('layout')

        # type_ignore_reason: incomplete typing
        next(rowiter)  # skip status row
        example_row = next(rowiter)

        if version == 3 and exc_method != 'update':
            # assert example row if insert or upsert
            # NOTE: example row/column excluded in update templates
            #       with edit_using__id=True
            example_row_val = example_row[2].value if template_layout == 'vertical' \
                else example_row[0].value
            if example_row_val not in ('e.g.', 'ex.'):
                raise BadExcelData('Example record on row 5 is missing')

        if version == 3 and exc_method == 'update':
            yield (
                _sheetname,
                org_name,
                ['_id'] + [c.value for c in names_row[HORIZONTAL_COL_OFFSET:]],
                _filter_vertical_bumf(sheet, len(names_row), start_col=4) if
                template_layout == 'vertical' else
                _filter_bumf((row[1:] for row in rowiter), HEADER_ROWS_V3),
                'update')
        elif version == 3 and exc_method == 'insert':
            yield (
                _sheetname,
                org_name,
                [c.value for c in names_row[HORIZONTAL_COL_OFFSET:]],
                _filter_vertical_bumf(sheet, len(names_row), start_col=4) if
                template_layout == 'vertical' else
                _filter_bumf((row[2:] for row in rowiter), HEADER_ROWS_V3),
                'insert')
        elif version == 3:
            yield (
                _sheetname,
                org_name,
                [c.value for c in names_row[HORIZONTAL_COL_OFFSET:]],
                _filter_vertical_bumf(sheet, len(names_row), start_col=4) if
                template_layout == 'vertical' else
                _filter_bumf((row[2:] for row in rowiter), HEADER_ROWS_V3),
                'upsert')
        else:
            raise BadExcelData(
                f'Unknown signature {sig!r}, must be one: v3, v3-insert, v3-update')


def _filter_bumf(rowiter: Iterator[Any],
                 header_rows: int) -> Iterator[Any]:
    i = header_rows
    for row in rowiter:
        i += 1
        values = [
            unescape(c.value) if isinstance(c.value, str) else c.value
            for c in row]
        # return next non-empty row
        if not all(_is_bumf(v) for v in values):
            yield i, values


def _filter_vertical_bumf(
        sheet: Worksheet,
        field_count: int,
        start_col: int = 4,
        start_row: int = 6) -> Iterator[Any]:
    """
    Transpose a vertical template into logical records.

    Each physical worksheet column represents a record.
    """
    rows = list(sheet.iter_rows(
        min_row=start_row,
        max_row=start_row + field_count - 1,
        min_col=start_col
    ))

    record_count = max(
        (len(row) for row in rows),
        default=0
    )

    for record_num in range(record_count):
        values = [
            # type_ignore_reason: incomplete typing
            unescape(row[record_num].value)  # type: ignore
            if isinstance(row[record_num].value, str)
            else row[record_num].value
            for row in rows
        ]

        if all(_is_bumf(v) for v in values):
            break

        yield start_col + record_num, values


def _is_bumf(value: Any) -> Union[str, bool]:
    """
    Return true if this value is filler, en route to skipping over empty lines

    :param value: value to check
    :type value: object

    :return: whether the value is filler
    :rtype: bool
    """
    if isinstance(value, str):
        return value.strip() == ''
    return value is None


def get_records(rows: Iterator[Any],
                fields: List[Any],
                primary_key_fields: List[str],
                choice_fields: Dict[str, Any]) -> List[Tuple[Any, Any]]:
    """
    Truncate/pad empty/missing records to expected row length, canonicalize
    cell content, and return resulting record list.

    :param upload_data: generator producing rows of content
    :type upload_data: generator
    :param fields: collection of fields specified in JSON schema
    :type fields: list or tuple
    :param primary_key_fields: list of field ids making up the PK
    :type primary_key_fields: list of strings
    :param choice_fields: {field_id: 'full'/True/False}
    :type choice_fields: dict

    :return: canonicalized records of specified upload data
    :rtype: tuple of dicts
    """
    records = []
    for n, row in rows:
        # trailing cells might be empty: trim row to fit
        while (row and
                (len(row) > len(fields)) and
                (row[-1] is None or row[-1] == '')):
            row.pop()
        while row and (len(row) < len(fields)):
            row.append(None)  # placeholder: canonicalize once only, below

        try:
            records.append(
                (n, dict((
                    f['datastore_id'],
                    canonicalize(
                        v,
                        f['datastore_type'],
                        f['datastore_id'] in primary_key_fields,
                        choice_fields.get(f['datastore_id'], False)))
                    for f, v in zip(fields, row))))
        except BadExcelData as e:
            raise BadExcelData('Row {0}:'.format(n) + ' ' + e.message)

    return records


# XXX remove this function once we upgrade to openpyxl 2.4
def unescape(value: str) -> str:
    """
    copy of unescape from openpyxl.utils.escape, openpyxl version 2.4.x
    """
    ESCAPED_REGEX = re.compile("_x([0-9A-Fa-f]{4})_")

    def _sub(match: Any):
        """
        Callback to unescape chars
        """
        return chr(int(match.group(1), 16))

    if "_x" in value:
        value = ESCAPED_REGEX.sub(_sub, value)

    return value
