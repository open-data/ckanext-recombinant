# coding: utf-8
"""
Excel v3 template and data-dictionary generation code
"""
import textwrap
import string
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.cell import Cell
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries
from openpyxl.formatting.rule import FormulaRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.styles import (
    NamedStyle,
    Alignment,
    Protection,
    PatternFill,
    Font
)
import re
from bs4 import BeautifulSoup, NavigableString, Tag

from typing import Any, Dict, List, Tuple, Optional, Union, cast
from ckanext.recombinant.types import (
    RecombinantGenoDict,
    RecombinantChromoDict,
    RecombinantFieldDict
)

from ckanext.recombinant.tables import get_geno
from ckanext.recombinant.errors import RecombinantException, RecombinantFieldError
from ckanext.recombinant.datatypes import datastore_type
from ckanext.recombinant.helpers import (
    recombinant_choice_fields, recombinant_language_text,
    _get_id_field_dict)

from ckan.plugins.toolkit import _, h, config, request
from flask_babel import force_locale

from datetime import datetime
from decimal import Decimal

SHEET_PROTECTION = True
DEFAULT_TEMPLATE_VERSION = 3

HEADER_ROW, HEADER_HEIGHT = 1, 27
CHEADINGS_ROW, CHEADINGS_HEIGHT = 2, 22
CHEADINGS_MIN_WIDTH = 10
LINE_HEIGHT = 15  # extra lines of text in same cell
CODE_ROW = 3
CSTATUS_ROW, CSTATUS_HEIGHT = 4, 6
EXAMPLE_ROW, DEFAULT_EXAMPLE_HEIGHT = 5, 15
EXAMPLE_MERGE = 'A5:B5'
FREEZE_PANES = 'C5'
DATA_FIRST_ROW, DEFAULT_DATA_HEIGHT = 6, 24
DEFAULT_DATA_WIDTH = 65
DEFAULT_FIELD_WIDTH = 35
DEFAULT_DATA_NUM_RECORDS = 2000
RSTATUS_COL, RSTATUS_COL_NUM = 'A', 1
RSTATUS_WIDTH = 1
RPAD_COL, RPAD_COL_NUM = 'B', 2
RPAD_WIDTH = 3
DATA_FIRST_COL, DATA_FIRST_COL_NUM = 'C', 3
ESTIMATE_WIDTH_MULTIPLE_1 = 1.3
ESTIMATE_WIDTH_MULTIPLE_1_CHARS = 20
ESTIMATE_WIDTH_MULTIPLE_2 = 1.0
EDGE_RANGE = 'A1:A4'

VERTICAL_EXAMPLE_COL, VERTICAL_EXAMPLE_COL_NUM = 'C', 3
VERTICAL_FIELD_COL, VERTICAL_FIELD_COL_NUM = 'B', 2

REF_HEADER1_ROW, REF_HEADER1_HEIGHT = 1, 27
REF_HEADER2_ROW, REF_HEADER2_HEIGHT = 2, 27
REF_FIRST_ROW = 4
REF_FIELD_NUM_COL, REF_FIELD_NUM_COL_NUM = 'A', 1
REF_FIELD_NUM_MERGE = 'A{row}:B{row}'
REF_FIELD_TITLE_HEIGHT = 24
REF_FIELD_TITLE_MERGE = 'C{row}:E{row}'
REF_FIELD_ATTR_MERGE = 'D{row}:E{row}'
REF_SEC_BREAK_MERGE = 'A{row}:E{row}'
REF_KEY_COL, REF_KEY_COL_NUM = 'C', 3
REF_KEY_WIDTH = 18
REF_VALUE_COL, REF_VALUE_COL_NUM = 'D', 4
REF_VALUE_WIDTH = 114
REF_VALUE_ORG_COL, REF_VALUE_ORG_COL_NUM = 'E', 5
REF_ORG_WIDTH = 25
REF_CHOICE_HEADING_HEIGHT = 24
REF_EDGE_RANGE = 'A1:A2'

DEFAULT_YEAR_MIN, DEFAULT_YEAR_MAX = '2018-50', '2018+50'

DEFAULT_EDGE_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FF336B87'},
    'Font': {'color': 'FFFFFFFF'}}
DEFAULT_HEADER_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FF90AFC5'},
    'Font': {'bold': True, 'size': 16}}
DEFAULT_CHEADING_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FF90AFC5'},
    'Alignment': {'wrapText': True},
    'Font': {'color': 'FF000000', 'underline': 'single'}}
DEFAULT_EXAMPLE_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFDDD9C4'},
    'Alignment': {'wrapText': True, 'vertical': 'top'}}
DEFAULT_ERROR_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFC00000'},
    'Font': {'color': 'FFFFFFFF'}}
DEFAULT_REF_HEADER2_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FF90AFC5'},
    'Alignment': {'vertical': 'center'}}
REF_NUMBER_STYLE = {}
REF_TITLE_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFFFFFFF'},
    'Font': {'underline': 'single'}}
REF_ATTR_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFFFFFFF'},
    'Font': {'color': 'FF666666'},
    'Alignment': {'vertical': 'top'}}
REF_SUBATTR_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FF8C8351'},
    'Font': {'color': 'FFF8F8F8', 'bold': True},
    'Alignment': {'vertical': 'top'}}
REF_SEC_BREAK_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFEBEBEB'},
    'Font': {'color': 'FFEBEBEB', 'bold': False},
    'Alignment': {'vertical': 'top'}}
RECO__ID_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFEBEBEB'},
    'Font': {'color': 'FF030303', 'bold': False},
    'Alignment': {'vertical': 'top'}}
REF_VALUE_STYLE = {
    'Alignment': {'wrapText': True, 'vertical': 'top'}}
REF_PAPER_STYLE = {
    'PatternFill': {'patternType': 'solid', 'fgColor': 'FFFFFFFF'}}
TYPE_HERE_STYLE = {
    'Font': {'bold': True, 'size': 16}}
DEFAULT_HYPERLINK_COLOR = 'FF0563C1'


def cell_layout(field_num: int, record_num: int,
                vertical_layout: bool = False) -> Tuple[int, int]:
    """
    Return the worksheet coordinates for a data cell.

    Resolves the physical row and column for a cell based on the
    field and record indices, supporting both horizontal and vertical
    template layouts.
    """
    if vertical_layout:
        return (
            DATA_FIRST_ROW + field_num,
            DATA_FIRST_COL_NUM + record_num,
        )
    return (
        DATA_FIRST_ROW + record_num,
        DATA_FIRST_COL_NUM + field_num,
    )


def field_position(field_num: int,
                   vertical_layout: bool = False,
                   field_offset: int = 0) -> Tuple[int, int]:
    """
    Return the worksheet coordinates for a field's label.

    Resolves the physical row and column used to display a field's
    heading or label based on the template layout.
    """
    if vertical_layout:
        return DATA_FIRST_ROW + field_num + field_offset, RPAD_COL_NUM
    return CHEADINGS_ROW, DATA_FIRST_COL_NUM + field_num + field_offset


def record_status_cell(record_num: int,
                       vertical_layout: bool = False) -> Tuple[int, int]:
    """
    Return the worksheet coordinates for a record's status cell.

    Resolves the physical row and column for the status indicator
    associated with a record, based on the template layout.
    """
    if vertical_layout:
        return CSTATUS_ROW, DATA_FIRST_COL_NUM + record_num
    return DATA_FIRST_ROW + record_num, RSTATUS_COL_NUM


def record_validation_range(field_num: int, data_num_records: int,
                            vertical_layout: bool = False,
                            field_offset: int = 0) -> str:
    """
    Return the worksheet range used for a field's data validation.

    Calculates the range of data cells belonging to a field,
    accounting for the template layout. The range spans the configured
    number of records in the direction in which records are arranged.
    """
    if vertical_layout:
        row = DATA_FIRST_ROW + field_num + field_offset
        col1 = DATA_FIRST_COL_NUM
        colN = col1 + data_num_records - 1
        return f'{get_column_letter(col1)}{row}:{get_column_letter(colN)}{row}'
    col = DATA_FIRST_COL_NUM + field_num + field_offset
    row1 = DATA_FIRST_ROW
    rowN = row1 + data_num_records - 1
    return f'{get_column_letter(col)}{row1}:{get_column_letter(col)}{rowN}'


def field_cell_ref(sheet_name: str, field_num: int,
                   vertical_layout: bool = False,
                   field_offset: int = 0) -> str:
    """
    Return the Excel string reference to a cell.
    """
    row, col = cell_layout(field_num + field_offset, 0, vertical_layout)
    if vertical_layout:
        return "'{sheet}'!{{num}}{row}".format(
            sheet=sheet_name, row=row)
    return "'{sheet}'!{col}{{num}}".format(
        sheet=sheet_name, col=get_column_letter(col))


def field_range_ref(sheet_name: str, field_num: int,
                    vertical_layout: bool = False,
                    field_offset: int = 0) -> str:
    """
    Return the Excel string reference to a cell range.
    """
    row, col = cell_layout(field_num + field_offset, 0, vertical_layout)
    if vertical_layout:
        return "'{sheet}'!{col1}{row}:{{num}}{row}".format(
            sheet=sheet_name,
            col1=get_column_letter(DATA_FIRST_COL_NUM),
            row=row)
    return "'{sheet}'!{col}{row1}:{col}{{num}}".format(
        sheet=sheet_name,
        col=get_column_letter(col),
        row1=DATA_FIRST_ROW)


def excel_template(dataset_type: str,
                   org: Dict[str, Any],
                   edit_using__id: bool = False,
                   edit_rows: Optional[int] = None,
                   resource_name: Optional[str] = None) -> Tuple[Workbook,
                                                                 Dict[str, Any]]:
    """
    return an openpyxl.Workbook object containing the sheet and header fields
    for passed dataset_type and org. Supports version 3 templates.

    if `edit_using__id` is True the template will include a read-only `_id`
    column and can only be used for editing existing records.
    """
    geno = get_geno(dataset_type)
    version = geno.get('template_version', DEFAULT_TEMPLATE_VERSION)

    if version < DEFAULT_TEMPLATE_VERSION:
        raise RecombinantException(_('Unsupported template version: %s') % version)

    book = Workbook()
    # type_ignore_reason: incomplete typing
    sheet: Worksheet = book.active  # type: ignore
    refs = []
    choice_ranges = []
    choice_fields = []
    resource_index = 0
    helper_links = None

    if version >= 3:
        _build_styles(book, geno)
        helper_links = _populate_choice_helper_sheet(
            book, geno, org, edit_using__id,
            edit_rows, resource_name)
    for rnum, chromo in enumerate(geno['resources'], 1):
        if chromo['revision_table']:
            # needs empty value for zip enumeration below
            choice_ranges.append(None)
            choice_fields.append(None)
            continue
        if (
          edit_using__id and edit_rows and
          resource_name and chromo['resource_name'] != resource_name
        ):
            # needs empty value for zip enumeration below
            choice_ranges.append(None)
            choice_fields.append(None)
            continue
        if version >= 3:
            _append_resource_ref_header(geno, refs, rnum)
            cranges, cfields = _populate_excel_sheet(
                book, sheet, version, geno, chromo, org, refs, rnum,
                edit_using__id, edit_rows, helper_links)
            choice_ranges.append(cranges)
            choice_fields.append(cfields)
            if resource_name and chromo['resource_name'] == resource_name:
                resource_index = rnum - 1
            sheet.protection.enabled = SHEET_PROTECTION
            sheet.protection.formatRows = False
            sheet.protection.formatColumns = False
        # type_ignore_reason: incomplete typing
        sheet: Worksheet = book.create_sheet()

    if version >= 3:
        _populate_reference_sheet(sheet, geno, refs, helper_links)
    sheet.title = 'reference'
    sheet.protection.enabled = SHEET_PROTECTION

    if version == 2:
        return book, {}

    if helper_links:
        sheet = book['choice_helper']
        book.move_sheet(sheet, offset=len(book.worksheets) - 1)

    for i, (chromo, cranges) in enumerate(
            zip(geno['resources'], choice_ranges), 1):
        if (
            edit_using__id and edit_rows and
            resource_name and chromo['resource_name'] != resource_name
        ):
            continue
        # type_ignore_reason: incomplete typing
        sheet: Worksheet = book.create_sheet()
        _populate_excel_e_sheet(sheet, chromo, cranges,
                                edit_using__id)
        sheet.title = 'e{i}'.format(i=i)
        sheet.protection.enabled = SHEET_PROTECTION
        sheet.sheet_state = 'hidden'
        # type_ignore_reason: incomplete typing
        sheet: Worksheet = book.create_sheet()
        _populate_excel_r_sheet(sheet, chromo,
                                edit_using__id)
        sheet.title = 'r{i}'.format(i=i)
        sheet.protection.enabled = SHEET_PROTECTION
        sheet.sheet_state = 'hidden'
    return book, choice_fields[resource_index]


def append_data(book: Workbook,
                record_data: List[Dict[str, Any]],
                chromo: RecombinantChromoDict,
                edit_using__id: bool = False,
                choice_fields: Optional[Dict[str, Any]] = None) -> Workbook:

    """
    fills rows of an openpyxl.Workbook with selected data from a datastore resource
    """
    # type_ignore_reason: incomplete typing
    sheet: Worksheet = book[chromo['resource_name']]

    if edit_using__id:
        # make RPAD column wider to use for record _id values
        sheet.column_dimensions[RPAD_COL].width = REF_KEY_WIDTH

    for record_num, record in enumerate(record_data):
        if edit_using__id:
            _rownum, _colnum = cell_layout(0, record_num, chromo['excel_vertical'])
            _id_cell = cast(Cell, sheet.cell(
                row=_rownum, column=_colnum))
            _id_cell.value = record['_id']
            _id_cell.style = 'reco__id'
            _id_cell.alignment = Alignment(wrap_text=True, vertical='bottom')
        for field_num, field in template_cols_fields(chromo):
            if field['datastore_id'] not in record:
                raise RecombinantFieldError(field['datastore_id'])
            _rownum, _colnum = cell_layout(field_num + (1 if edit_using__id else 0),
                                           record_num, chromo['excel_vertical'])
            value = record[field['datastore_id']]
            # map full text choices
            if (
                choice_fields and field['datastore_type'] != '_text' and
                field['datastore_id'] in choice_fields and
                field.get('excel_full_text_choices', False)
            ):
                choices = choice_fields[field['datastore_id']]
                choice_labels = {
                    key: recombinant_language_text(label)
                    for key, label in choices
                }

                def full_text_choice(_choice: str) -> str:
                    label = choice_labels.get(_choice, choice_labels.get(str(_choice)))
                    if label is not None:
                        return '{0}: {1}'.format(_choice, label)
                    return _choice

                if isinstance(value, list):
                    value = [full_text_choice(choice) for choice in value]
                else:
                    value = full_text_choice(value)
            item = datastore_type_format(value, field['datastore_type'])
            cast(Cell, sheet.cell(row=_rownum, column=_colnum)).value = item

    return book


def datastore_type_format(value: Any,
                          datastore_type: str) -> Optional[Any]:

    if value is None:
        return None

    numeric_types = ['money', 'year', 'int', 'bigint', 'numeric']
    if isinstance(value, list):
        item = ', '.join(str(e) for e in value)
    elif datastore_type == 'date':
        item = datetime.strptime(value, "%Y-%m-%d").date()
    elif datastore_type == 'timestamp':
        item = datetime.strptime(value, "%Y-%m-%d %H:%M:%S %Z")
    elif datastore_type in numeric_types:
        if datastore_type == 'money' and isinstance(value, str):
            # support any old money type columns
            value = value.replace('$', '').replace(',', '')
        item = Decimal(value)
    else:
        item = value

    return item


def excel_data_dictionary(geno: RecombinantGenoDict,
                          published_resource: bool = False,
                          org: Optional[Dict[str, Any]] = None):
    """
    return an openpyxl.Workbook object containing the field reference
    from geno, one sheet per language
    """
    book = Workbook()
    # type_ignore_reason: incomplete typing
    sheet: Worksheet = book.active  # type: ignore

    _build_styles(book, geno)
    _locales_offered = config.get('ckan.locales_offered', ['en'])
    if not isinstance(_locales_offered, list):
        _locales_offered = _locales_offered.split()
    for lang in _locales_offered:
        # type_ignore_reason: incomplete typing
        if sheet is None:  # type: ignore
            # type_ignore_reason: incomplete typing
            sheet: Worksheet = book.create_sheet()  # type: ignore

        sheet.title = lang.upper()
        request.environ['CKAN_LANG'] = lang  # needed for recombinant_language_text
        with force_locale(lang):

            refs = []
            for rnum, chromo in enumerate(geno['resources'], 1):
                _append_resource_ref_header(geno, refs, rnum)
                if chromo['edit_using__id']:
                    _append_field_ref_rows(refs, _get_id_field_dict(), link=None)

                org_specifc_fields = chromo.get('org_specific_fields', [])

                choice_fields = recombinant_choice_fields(
                    chromo['resource_name'],
                    all_languages=bool(published_resource and org_specifc_fields),
                    org_name=org.get('name', None) if org else None)

                for field in chromo['fields']:
                    if not field.get('import_template_include', True):
                        continue
                    if not published_resource and field.get(
                      'published_resource_computed_field', False):
                        continue
                    _append_field_ref_rows(refs, field, link=None)

                    if field['datastore_id'] in choice_fields:
                        full_text_choices = (
                            field['datastore_type'] != '_text' and field.get(
                                'excel_full_text_choices', False))
                        _append_field_choices_rows(
                            refs,
                            choice_fields[field['datastore_id']],
                            full_text_choices=full_text_choices,
                            org=org if field['datastore_id']
                            in org_specifc_fields else None,
                            published_resource=published_resource,
                            org_specifc_field=field['datastore_id']
                            in org_specifc_fields,
                            choices_suffix=field.get('choices_suffix_filter'))

            _populate_reference_sheet(sheet, geno, refs)
            # type_ignore_reason: incomplete typing
            sheet = None  # type: ignore

    return book


def estimate_width_from_length(length: int) -> float:
    range1 = max(length, ESTIMATE_WIDTH_MULTIPLE_1_CHARS)
    range2 = length - range1
    return (
        range1 * ESTIMATE_WIDTH_MULTIPLE_1 +
        range2 * ESTIMATE_WIDTH_MULTIPLE_2)


def estimate_width(text: str) -> float:
    return max(estimate_width_from_length(len(s)) for s in str(text).split('\n'))


def calculate_row_height(text: str, width: float, line_height: float) -> float:
    calc_width = width - (ESTIMATE_WIDTH_MULTIPLE_1_CHARS * ESTIMATE_WIDTH_MULTIPLE_1)
    cwidth = max(1, int(
        calc_width // ESTIMATE_WIDTH_MULTIPLE_2 + ESTIMATE_WIDTH_MULTIPLE_1_CHARS))
    lines = 0
    for paragraph in str(text).split('\n'):
        lines += max(1, len(textwrap.wrap(paragraph, width=cwidth)))
    return lines * line_height


def _build_styles(book: Workbook,
                  geno: RecombinantGenoDict):
    """
    Add styles to workbook
    """
    build_named_style(book, 'reco_edge', dict(
        DEFAULT_EDGE_STYLE, **geno.get('excel_edge_style', {})))
    build_named_style(book, 'reco_header', dict(
        DEFAULT_HEADER_STYLE, **geno.get('excel_header_style', {})))
    build_named_style(book, 'reco_header2', dict(
        DEFAULT_REF_HEADER2_STYLE, **geno.get('excel_header_style', {})))
    build_named_style(book, 'reco_cheading', dict(
        DEFAULT_CHEADING_STYLE, **geno.get('excel_column_heading_style', {})))
    build_named_style(book, 'reco_example', dict(
        DEFAULT_EXAMPLE_STYLE, **geno.get('excel_example_style', {})))
    build_named_style(book, 'reco_error', dict(
        DEFAULT_ERROR_STYLE, **geno.get('excel_error_style', {})))
    build_named_style(book, 'reco_ref_number', REF_NUMBER_STYLE)
    build_named_style(book, 'reco_ref_title', REF_TITLE_STYLE)
    build_named_style(book, 'reco_ref_attr', REF_ATTR_STYLE)
    build_named_style(book, 'reco_ref_subattr', REF_SUBATTR_STYLE)
    build_named_style(book, 'reco_ref_value', REF_VALUE_STYLE)
    build_named_style(book, 'reco_sec_break', REF_SEC_BREAK_STYLE)
    build_named_style(book, 'reco__id', RECO__ID_STYLE)
    return
    # FIXME: fix hyperlinks in excel_column_heading_style / DEFAULT_CHEADING_STYLE
    _apply_hyperlink_color(
        book, 'Hyperlink',
        geno.get('excel_hyperlink_style', DEFAULT_HYPERLINK_COLOR))
    _apply_hyperlink_color(
        book, 'Followed Hyperlink',
        geno.get('excel_hyperlink_style', DEFAULT_HYPERLINK_COLOR))


def _apply_hyperlink_color(book: Workbook, style_name: str, color: str):
    if style_name in book.named_styles:
        # type_ignore_reason: incomplete typing
        style_obj: NamedStyle = book._named_styles[style_name]  # type: ignore
    else:
        style_obj: NamedStyle = NamedStyle(name=style_name)
    font: Font = style_obj.font
    font.color = color
    font.underline = "single"
    style_obj.font = font
    if style_name not in book.named_styles:
        book.add_named_style(style_obj)


def _populate_excel_sheet(book: Workbook,
                          sheet: Worksheet,
                          version: int,
                          geno: RecombinantGenoDict,
                          chromo: RecombinantChromoDict,
                          org: Dict[str, Any],
                          refs: List[Tuple[Optional[str], List[Any]]],
                          resource_num: int,
                          edit_using__id: bool,
                          edit_rows: Optional[int],
                          helper_links: Optional[Dict[Tuple[str, str], str]] = None
                          ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Format openpyxl sheet for the resource definition chromo and org.
    (Version 4)

    refs - list of rows to add to reference sheet, modified
        in place from this function
    resource_num - 1-based index of resource

    returns cranges dict of {datastore_id: reference_key_range}
    """
    sheet.title = chromo['resource_name']

    cranges = {}
    if edit_using__id and edit_rows is not None:
        data_num_records = edit_rows
    else:
        data_num_records = chromo.get('excel_data_num_rows',
                                      chromo.get('excel_data_num_records',
                                                 DEFAULT_DATA_NUM_RECORDS))

    required_style = dict(
        dict(DEFAULT_EDGE_STYLE, **geno.get('excel_edge_style', {})),
        **geno.get('excel_required_style', {}))
    error_style = dict(
        DEFAULT_ERROR_STYLE, **geno.get('excel_error_style', {}))
    header_style = dict(
        DEFAULT_HEADER_STYLE, **geno.get('excel_header_style', {}))
    cheadings_style = dict(
        DEFAULT_CHEADING_STYLE,
        **geno.get('excel_column_heading_style', {}))
    example_style = dict(
        DEFAULT_EXAMPLE_STYLE, **geno.get('excel_example_style', {}))

    # create rows so we can set all heights
    for i in range(1, DATA_FIRST_ROW + data_num_records):
        cast(Cell, sheet.cell(row=i, column=1)).value = None

    field_offset = 1 if edit_using__id else 0
    if edit_using__id:
        _edit_field = _get_id_field_dict()
        sheet.row_dimensions[EXAMPLE_ROW].hidden = True
        _id_label = _edit_field['label']
        _id_row = DATA_FIRST_ROW if chromo['excel_vertical'] else CHEADINGS_ROW
        fill_cell(
            sheet,
            row=_id_row,
            column=RPAD_COL_NUM,
            value=_(_id_label),
            style='reco_cheading')
        _id_cell = cast(Cell, sheet.cell(row=_id_row, column=RPAD_COL_NUM))
        _id_cell.hyperlink = '#reference!{colA}{row1}:{colZ}{rowN}'.format(
            colA=REF_FIELD_NUM_COL,
            row1=REF_FIRST_ROW + 2,
            colZ=REF_VALUE_COL,
            rowN=REF_FIRST_ROW + 4)
        _append_field_ref_rows(refs, _edit_field, link="#'{sheet}'!{col}{row}".format(
            sheet=sheet.title, col=RPAD_COL, row=DATA_FIRST_ROW))
    else:
        example_label_col = 3
        if not chromo['excel_vertical']:
            sheet.merge_cells(EXAMPLE_MERGE)
            example_label_col = 1
        fill_cell(
            sheet, EXAMPLE_ROW, example_label_col, _('e.g.'), 'reco_example'
        )
        if chromo['excel_vertical']:
            cast(Cell, sheet.cell(row=EXAMPLE_ROW, column=RPAD_COL_NUM)).style = \
                'reco_cheading'
            cast(Cell, sheet.cell(row=EXAMPLE_ROW, column=RSTATUS_COL_NUM)).style = \
                'reco_cheading'

        else:
            fill_cell(
                sheet,
                DATA_FIRST_ROW,
                RPAD_COL_NUM,
                '=IF(r{rnum}!{col}{row},"","▶")'.format(
                    rnum=resource_num,
                    col=RPAD_COL,
                    row=DATA_FIRST_ROW),
                TYPE_HERE_STYLE)

    restriction = ''
    sig = f'v{version}'
    if chromo['edit_using__id']:
        # template is update-only or insert-only
        restriction = ' \N{em dash} ' + (
            _('Edit existing records') if edit_using__id
            else _('Create new records'))
        sig += '-update' if edit_using__id else '-insert'
    else:
        sig += '-upsert'
    if chromo['excel_vertical']:
        sig += '-vertical'
    else:
        sig += '-horizontal'

    fill_cell(
        sheet,
        HEADER_ROW,
        DATA_FIRST_COL_NUM,
        recombinant_language_text(chromo['title'])
        + ' \N{em dash} ' + org_title_lang_hack(org['title'])
        + restriction,
        'reco_header')

    # template version
    cast(Cell, sheet.cell(row=CODE_ROW, column=1)).value = sig
    # allow only upload to this org
    cast(Cell, sheet.cell(row=CODE_ROW, column=2)).value = org['name']

    cheadings_dimensions = sheet.row_dimensions[CHEADINGS_ROW]
    cheadings_default_height = cheadings_dimensions.height if \
        cheadings_dimensions.height \
        else sheet.sheet_format.customHeight if sheet.sheet_format.customHeight \
        else sheet.sheet_format.defaultRowHeight

    choice_fields = recombinant_choice_fields(
        chromo['resource_name'], org_name=org.get('name', None) if org else None)
    col_letter = 'C'

    for field_num, field in template_cols_fields(chromo):
        field_row, field_col = field_position(field_num, chromo['excel_vertical'],
                                              field_offset)
        field_heading = recombinant_language_text(
            field.get('excel_heading', field['label'])).strip()
        # type_ignore_reason: incomplete typing
        cheadings_dimensions.height = max(
            cheadings_default_height + CHEADINGS_HEIGHT,
            field_heading.count('\n') * LINE_HEIGHT + CHEADINGS_HEIGHT)

        col_heading_style = 'reco_cheading'
        if 'excel_column_heading_style' in field:
            # use geno column heading style as base, just override keys
            col_heading_style = dict(
                dict(
                    DEFAULT_CHEADING_STYLE,
                    **geno.get('excel_column_heading_style', {})),
                **field['excel_column_heading_style'])
            apply_style(cast(Cell, sheet.cell(
                row=HEADER_ROW, column=field_col)), col_heading_style)
            apply_style(cast(Cell, sheet.cell(
                row=CSTATUS_ROW, column=field_col)), col_heading_style)

        fill_cell(
            sheet,
            field_row,
            field_col,
            field_heading,
            col_heading_style)
        cast(Cell, sheet.cell(row=field_row, column=field_col)).alignment = Alignment(
            wrap_text=True, vertical=('top' if chromo['excel_vertical'] else 'bottom'))

        reference_row1 = len(refs) + REF_FIRST_ROW

        # match against db columns, hidden datastore_ids for read_excel
        cast(Cell, sheet.cell(row=CODE_ROW,
                              column=DATA_FIRST_COL_NUM + field_num)).value = \
            field['datastore_id']

        example_row, example_col = field_position(field_num, chromo['excel_vertical'],
                                                  field_offset)
        if chromo['excel_vertical']:
            example_col += 1
        else:
            example_row = EXAMPLE_ROW
        example = chromo['examples']['record'].get(field['datastore_id'], '')
        fill_cell(
            sheet,
            example_row,
            example_col,
            ','.join(example) if isinstance(example, list) else example,
            'reco_example')

        col_letter = get_column_letter(field_col)

        # jump to first error/required cell in column
        status_row = CSTATUS_ROW
        status_col = DATA_FIRST_COL_NUM + field_num + field_offset
        status_ref = f'{get_column_letter(status_col)}{status_row}'
        formula = (
            '=IF(\'e{rnum}\'!{status_ref}>0,'
            'HYPERLINK("#"&ADDRESS(\'e{rnum}\'!{status_ref},'
            '{target_col},4),""),'
            'IF(\'r{rnum}\'!{status_ref}>0,'
            'HYPERLINK("#"&ADDRESS(\'r{rnum}\'!{status_ref},'
            '{target_col},4),""),""))'
        ).format(
            rnum=resource_num,
            status_ref=status_ref,
            target_col=status_col
        )
        if chromo['excel_vertical']:
            status_row = DATA_FIRST_ROW + field_num + field_offset
            status_col = RSTATUS_COL_NUM
            target_row = status_row
            status_ref = f'A{status_row}'
            formula = (
                '=IF(\'e{rnum}\'!{status_ref}>0,'
                'HYPERLINK("#"&ADDRESS({target_row},'
                '\'e{rnum}\'!{status_ref},4),""),'
                'IF(\'r{rnum}\'!{status_ref}>0,'
                'HYPERLINK("#"&ADDRESS({target_row},'
                '\'r{rnum}\'!{status_ref},4),""),""))'
            ).format(
                rnum=resource_num,
                status_ref=status_ref,
                target_row=target_row
            )
        fill_cell(
            sheet,
            status_row,
            status_col,
            formula,
            col_heading_style)

        col = sheet.column_dimensions[col_letter]
        if 'excel_column_width' in field:
            col.width = field['excel_column_width']
        else:
            col.width = max(estimate_width(field_heading), CHEADINGS_MIN_WIDTH)
        if chromo['excel_vertical'] and 'excel_row_height' in field:
            sheet.row_dimensions[field_row].height = field['excel_row_height']

        # if (
        #     chromo['excel_vertical'] and
        #     get_column_letter(field_col + 1) != DATA_FIRST_COL
        # ):
        #     continue
        # if (
        #     not chromo['excel_vertical'] and
        #     field_row != EXAMPLE_ROW
        # ):
        #     continue

        validation_range = record_validation_range(field_num, data_num_records,
                                                   chromo['excel_vertical'],
                                                   field_offset)

        xl_format = datastore_type[field['datastore_type']].xl_format
        alignment = Alignment(wrap_text=True, vertical='top')
        col_style = NamedStyle(
            name='reco_{0}_{1}{2}'.format(resource_num, field_row, col_letter),
            number_format=xl_format,
            alignment=alignment,
            protection=Protection(locked=False))
        book.add_named_style(col_style)
        for row in sheet[validation_range]:
            for c in row:
                c.style = col_style.name
        ex_cell: Cell = cast(Cell, sheet.cell(row=EXAMPLE_ROW, column=field_col))
        if chromo['excel_vertical']:
            ex_cell = cast(Cell, sheet.cell(row=field_row, column=DATA_FIRST_COL_NUM))
        ex_cell.number_format = xl_format
        ex_cell.alignment = alignment

        _append_field_ref_rows(refs, field, "#'{sheet}'!{col}{row}".format(
            sheet=sheet.title, col=col_letter, row=field_row))

        org_specifc_fields = chromo.get('org_specific_fields', [])

        if field['datastore_id'] in choice_fields:
            full_text_choices = (
                field['datastore_type'] != '_text' and field.get(
                    'excel_full_text_choices', False))
            ref1 = len(refs) + REF_FIRST_ROW
            helper_target = None
            if helper_links:
                helper_target = helper_links.get(
                    (chromo['resource_name'], field['datastore_id']), None)
            max_choice_width = _append_field_choices_rows(
                refs,
                choice_fields[field['datastore_id']],
                full_text_choices,
                org=org if field['datastore_id'] in org_specifc_fields else None,
                published_resource=False,
                org_specifc_field=field['datastore_id'] in org_specifc_fields,
                choices_suffix=field.get('choices_suffix_filter'),
                helper_target=helper_target)
            refN = len(refs) + REF_FIRST_ROW - 2
            if full_text_choices:
                if 'excel_column_width' not in field:
                    col.width = max(col.width, max_choice_width)
                # expand example
                for ck, cv in choice_fields[field['datastore_id']]:
                    if ck == example:
                        ex_cell.value = "{0}: {1}".format(ck, cv)
                        break

            choice_range = 'reference!${col}${ref1}:${col}${refN}'.format(
                col=REF_KEY_COL, ref1=ref1, refN=refN)
            user_choice_range = field.get('excel_choice_range_formula')
            if user_choice_range:
                choice_keys = set(
                    key for (_i, key, _i, _i) in string.Formatter().parse(
                        user_choice_range) if key != 'range' and key != 'range_top')
                choice_values = {}
                if choice_keys:
                    choice_values = {
                        f['datastore_id']: "{col}{num}".format(
                            col=get_column_letter(cn),
                            num=DATA_FIRST_ROW)
                        for cn, f in template_cols_fields(chromo)
                        if f['datastore_id'] in choice_keys}
                user_choice_range = user_choice_range.format(
                    range=choice_range,
                    range_top=choice_range.split(':')[0],
                    **choice_values)
            cranges[field['datastore_id']] = choice_range

            choices = [c[0] for c in choice_fields[field['datastore_id']]]
            if field['datastore_type'] != '_text':
                v = DataValidation(
                    type="list",
                    formula1=user_choice_range or choice_range,
                    allow_blank=True)
                v.errorTitle = 'Invalid choice'
                valid_keys = ', '.join(str(c) for c in choices)
                if len(valid_keys) < 40:
                    v.error = ('Please enter one of the valid keys: ' + valid_keys)
                else:
                    v.error = ('Please enter one of the valid keys shown on '
                               'sheet "reference" rows {0}-{1}'.format(ref1, refN))
                sheet.add_data_validation(v)
                v.add(validation_range)

        _cell = cast(Cell, sheet.cell(row=field_row, column=field_col))
        _cell.hyperlink = (
            '#reference!{colA}{row1}:{colZ}{rowN}'.format(
                colA=REF_FIELD_NUM_COL,
                row1=reference_row1,
                colZ=REF_VALUE_COL,
                rowN=len(refs) + REF_FIRST_ROW - 2))

    _add_conditional_formatting(
        sheet,
        chromo,
        resource_num,
        error_style,
        required_style,
        data_num_records)

    sheet.row_dimensions[HEADER_ROW].height = HEADER_HEIGHT
    sheet.row_dimensions[CODE_ROW].hidden = True
    sheet.row_dimensions[CSTATUS_ROW].height = CSTATUS_HEIGHT
    sheet.row_dimensions[EXAMPLE_ROW].height = chromo.get(
        'excel_example_height', DEFAULT_EXAMPLE_HEIGHT)
    for record_num in range(data_num_records):
        status_row, status_col = record_status_cell(record_num,
                                                    chromo['excel_vertical'])

        # jump to first error/required cell in row
        record_row = DATA_FIRST_ROW + record_num + field_offset
        if not chromo['excel_vertical']:
            sheet.row_dimensions[record_row].height = chromo.get(
                'excel_data_height', DEFAULT_DATA_HEIGHT)
        status_ref = f'A{record_row}'
        formula = (
            '=IF(\'e{rnum}\'!{status_ref}>0,'
            'HYPERLINK("#"&ADDRESS({record_row},'
            '\'e{rnum}\'!{status_ref},4),""),'
            'IF(\'r{rnum}\'!{status_ref}>0,'
            'HYPERLINK("#"&ADDRESS({record_row},'
            '\'r{rnum}\'!{status_ref},4),""),""))'
        ).format(
            rnum=resource_num,
            status_ref=status_ref,
            record_row=record_row
        )
        if chromo['excel_vertical']:
            record_col = DATA_FIRST_COL_NUM + record_num + field_offset
            status_ref = f'{get_column_letter(record_col)}{CSTATUS_ROW}'
            formula = (
                '=IF(e{rnum}!{status_ref}>0,'
                'HYPERLINK("#"&ADDRESS(e{rnum}!{status_ref},'
                '{record_col},4),""),'
                'IF(r{rnum}!{status_ref}>0,'
                'HYPERLINK("#"&ADDRESS(r{rnum}!{status_ref},'
                '{record_col},4),""),""))'
            ).format(
                rnum=resource_num,
                status_ref=status_ref,
                record_col=record_col
            )
            sheet.column_dimensions[get_column_letter(record_col)].width = chromo.get(
                'excel_data_width', DEFAULT_DATA_WIDTH)
        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = (
            formula
        )

    sheet.column_dimensions[RSTATUS_COL].width = RSTATUS_WIDTH
    sheet.column_dimensions[RPAD_COL].width = RPAD_WIDTH

    sheet.freeze_panes = sheet[FREEZE_PANES]

    # type_ignore_reason: incomplete typing
    apply_style(sheet.row_dimensions[HEADER_ROW], header_style)  # type: ignore
    apply_style(sheet.row_dimensions[CHEADINGS_ROW], cheadings_style)  # type: ignore
    apply_style(sheet.row_dimensions[CSTATUS_ROW], cheadings_style)  # type: ignore
    if chromo['excel_vertical']:
        apply_style(sheet.row_dimensions[EXAMPLE_ROW], cheadings_style)  # type: ignore
        if not edit_using__id:
            _numfields = len(list(template_cols_fields(chromo)))
            example_range = (
                f'{DATA_FIRST_COL}{EXAMPLE_ROW}:'
                f'{DATA_FIRST_COL}{DATA_FIRST_ROW + _numfields - 1}'
            )
            for row in sheet[example_range]:
                for cell in row:
                    cell.style = 'reco_example'
    else:
        apply_style(sheet.row_dimensions[EXAMPLE_ROW], example_style)  # type: ignore
    for (c,) in sheet[EDGE_RANGE]:
        c.style = 'reco_edge'

    # trying to set the active cell (not working yet)
    select = "{col}{row}".format(col=DATA_FIRST_COL, row=DATA_FIRST_ROW)
    # type_ignore_reason: incomplete typing
    sheet.sheet_view.selection[0].activeCell = select
    sheet.sheet_view.selection[0].sqref = select

    if chromo['excel_vertical']:
        if edit_using__id:
            sheet.column_dimensions[VERTICAL_EXAMPLE_COL].width = chromo.get(
                'excel_data_width', DEFAULT_DATA_WIDTH)
            cast(Cell, sheet.cell(row=DATA_FIRST_ROW,
                                  column=RSTATUS_COL_NUM)).style = 'reco_cheading'
        else:
            sheet.column_dimensions[VERTICAL_EXAMPLE_COL].width = chromo.get(
                'excel_field_width', DEFAULT_FIELD_WIDTH)
        sheet.column_dimensions[VERTICAL_FIELD_COL].width = chromo.get(
            'excel_field_width', DEFAULT_FIELD_WIDTH)

    return cranges, choice_fields


def _append_resource_ref_header(geno: RecombinantGenoDict,
                                refs: List[Tuple[Optional[str], List[Any]]],
                                rnum: int):
    """
    Add resource titles for all resources except
    the first one (unless if it has a different name)
    """
    if rnum == 1 and geno['resources'][rnum-1]['title'] == geno['title']:
        return
    refs.append(('sec_break', []))
    resource_title = recombinant_language_text(geno['resources'][rnum-1]['title'])
    refs.append(('resource_title', [resource_title]))


def _append_field_ref_rows(refs: List[Tuple[Optional[str], List[Any]]],
                           field: RecombinantFieldDict,
                           link: Optional[str]):
    refs.append(('sec_break', []))
    label = recombinant_language_text(field['label'])
    refs.append(('title', [(link, label) if link else label]))
    refs.append(('attr', [
        _('ID'),
        field['datastore_id']]))
    if field.get('description'):
        refs.append(('attr', [
            _('Description'),
            _markdown_to_excel(recombinant_language_text(field['description']))
        ]))
    if field.get('obligation'):
        refs.append(('attr', [
            _('Obligation'),
            recombinant_language_text(field['obligation'])]))
    if field.get('occurrence'):
        refs.append(('attr', [
            _('Occurrence'),
            recombinant_language_text(field['occurrence'])]))
    if field.get('validation'):
        refs.append(('attr', [
            _('Validation'),
            recombinant_language_text(field['validation'])]))
    if field.get('format_type'):
        refs.append(('attr', [
            _('Format'),
            recombinant_language_text(field['format_type'])]))
    if field.get('max_chars'):
        refs.append(('attr', [
            _('Character Limit'),
            field['max_chars']]))


def _append_field_choices_rows(refs: List[Tuple[Optional[str], List[Any]]],
                               choices: Dict[str, Any],
                               full_text_choices: bool,
                               org: Optional[Dict[str, Any]] = None,
                               published_resource: bool = False,
                               org_specifc_field: bool = False,
                               choices_suffix: Optional[Dict[str, Any]] = None,
                               helper_target: Optional[str] = None):
    if choices_suffix:
        refs.append(('choice heading', [_('Value suffixes')]))
        for suffix, _labels in choices_suffix.items():
            suffix_label = recombinant_language_text(_labels)
            refs.append(('choice', [str(suffix), suffix_label]))
    if published_resource and org_specifc_field:
        refs.append(('choice heading', [_('Values')]))
        headers = [_('Value'), _('Label'), _('Valid Organizations')]
        if full_text_choices:
            headers = [_('Value'), _('Valid Organizations')]
        refs.append(('choice subheading', headers))
    else:
        label = (
            _('Values') if not org or not org.get('title') else
            _('Values for {}').format(org_title_lang_hack(org['title']))
        )
        if helper_target and not published_resource:
            refs.append(('choice heading', [(helper_target, label)]))
        else:
            refs.append(('choice heading', [label]))
    max_length = 0
    for key, value in choices:
        _value = recombinant_language_text(value)
        if full_text_choices:
            choice = ['{0}: {1}'.format(key, _value)]
        elif str(key) == _value:
            choice = [str(key)]
        else:
            choice = [str(key), _value]
        if published_resource and org_specifc_field and isinstance(value, dict):
            choice.append(', '.join(value.get('valid_orgs', {}).keys()))
        refs.append(('choice' if not full_text_choices else
                     'choice_full_text', choice))
        max_length = max(max_length, len(choice[0]))  # used for full_text_choices
    return estimate_width_from_length(max_length)


def _populate_reference_sheet(
        sheet: Worksheet,
        geno: RecombinantGenoDict,
        refs: List[Tuple[Optional[str], List[Any]]],
        helper_links: Optional[Dict[Tuple[str, str], str]] = None):
    field_count = 1

    for i in range(1, 3):
        sheet.merge_cells(REF_FIELD_TITLE_MERGE.format(row=i))
    header1_style = dict(DEFAULT_HEADER_STYLE, **geno.get(
        'excel_header_style', {}))
    header2_style = dict(DEFAULT_REF_HEADER2_STYLE, **geno.get(
        'excel_header_style', {}))
    fill_cell(
        sheet,
        REF_HEADER1_ROW,
        REF_KEY_COL_NUM,
        recombinant_language_text(geno['title']),
        'reco_header')
    # type_ignore_reason: incomplete typing
    apply_style(sheet.row_dimensions[REF_HEADER1_ROW], header1_style)  # type: ignore
    fill_cell(
        sheet,
        REF_HEADER2_ROW,
        REF_KEY_COL_NUM,
        _('Reference'),
        'reco_header2')
    # type_ignore_reason: incomplete typing
    apply_style(sheet.row_dimensions[REF_HEADER2_ROW], header2_style)  # type: ignore
    for (c,) in sheet[REF_EDGE_RANGE]:
        c.style = 'reco_edge'
    sheet.row_dimensions[REF_HEADER1_ROW].height = REF_HEADER1_HEIGHT
    sheet.row_dimensions[REF_HEADER2_ROW].height = REF_HEADER2_HEIGHT

    for row_number, (style, ref_line) in enumerate(refs, REF_FIRST_ROW - 1):
        if style == 'resource_title':
            sheet.merge_cells('B{row}:E{row}'.format(row=row_number))
            fill_cell(
                sheet,
                row_number,
                2,
                ref_line[0],
                'reco_header')
            # type_ignore_reason: incomplete typing
            apply_style(sheet.row_dimensions[row_number],  # type: ignore
                        header1_style)
            sheet.row_dimensions[row_number].height = HEADER_HEIGHT
            # Reset field counter as we are doing a different resource now
            field_count = 1
        else:
            link = None
            value = None
            if len(ref_line) == 2:
                value = str(ref_line[1]).strip()
                ref_line = [ref_line[0], value]
            elif len(ref_line) == 1 and isinstance(ref_line[0], tuple):
                link, value = ref_line[0]
                value = value.strip()
                ref_line = [value]

            for cnum, cval in enumerate(ref_line, REF_KEY_COL_NUM):
                cast(Cell, sheet.cell(row=row_number, column=cnum)).value = (
                    cval.strip().replace('\n', '\r\n'))

            key_cell: Cell = cast(Cell, sheet.cell(
                row=row_number, column=REF_KEY_COL_NUM))
            value_cell: Cell = cast(Cell, sheet.cell(
                row=row_number, column=REF_VALUE_COL_NUM))
            org_cell: Cell = cast(Cell, sheet.cell(
                row=row_number, column=REF_VALUE_ORG_COL_NUM))

            # always wrap text
            key_cell.alignment = Alignment(wrap_text=True, vertical='top')
            value_cell.alignment = Alignment(wrap_text=True, vertical='top')
            org_cell.alignment = Alignment(wrap_text=True, vertical='top')

            if len(ref_line) == 2 and value:
                ref_height = calculate_row_height(
                    str(key_cell.value), REF_KEY_WIDTH, LINE_HEIGHT) \
                    if key_cell.value else 0
                val_height = calculate_row_height(
                    str(value_cell.value), REF_VALUE_WIDTH, LINE_HEIGHT) \
                    if value_cell.value else 0
                org_height = calculate_row_height(
                    str(org_cell.value), REF_ORG_WIDTH, LINE_HEIGHT) \
                    if org_cell.value else 0
                sheet.row_dimensions[row_number].height = max(
                    ref_height, val_height, org_height)

            if style == 'sec_break':
                sheet.merge_cells(REF_SEC_BREAK_MERGE.format(row=row_number))
                section_break_cell: Cell = cast(Cell, sheet.cell(
                    row=row_number, column=REF_FIELD_NUM_COL_NUM))
                section_break_cell.style = 'reco_sec_break'
            if style == 'title':
                sheet.merge_cells(REF_FIELD_NUM_MERGE.format(row=row_number))
                sheet.merge_cells(REF_FIELD_TITLE_MERGE.format(row=row_number))
                fill_cell(
                    sheet,
                    row_number,
                    REF_FIELD_NUM_COL_NUM,
                    field_count,
                    'reco_ref_number')
                title_cell: Cell = cast(Cell, sheet.cell(
                    row=row_number, column=REF_KEY_COL_NUM))
                if link:
                    title_cell.hyperlink = link
                title_cell.style = 'reco_ref_title'
                sheet.row_dimensions[row_number].height = REF_FIELD_TITLE_HEIGHT
                field_count += 1
            elif style == 'choice':
                pad_cell: Cell = cast(Cell, sheet.cell(
                    row=row_number, column=REF_KEY_COL_NUM - 1))
                pad_cell.style = 'reco_example'
                key_cell.style = 'reco_example'
                value_cell.style = 'reco_example'
                org_cell.style = 'reco_example'
            elif style == 'choice_full_text':
                sheet.merge_cells(REF_FIELD_TITLE_MERGE.format(row=row_number))
                pad_cell: Cell = cast(Cell, sheet.cell(
                    row=row_number, column=REF_KEY_COL_NUM - 1))
                pad_cell.style = 'reco_example'
                key_cell.style = 'reco_example'
                value_cell.style = 'reco_example'
                org_cell.style = 'reco_example'
            elif style == 'attr':
                sheet.merge_cells(REF_FIELD_ATTR_MERGE.format(row=row_number))
                key_cell.style = 'reco_ref_attr'
                value_cell.style = 'reco_ref_value'
                org_cell.style = 'reco_ref_value'
            elif style == 'choice heading':
                sheet.merge_cells(REF_FIELD_TITLE_MERGE.format(row=row_number))
                key_cell.style = 'reco_ref_attr'
                value_cell.style = 'reco_ref_value'
                org_cell.style = 'reco_ref_value'
                if link:
                    cast(Cell, sheet.cell(row=row_number,
                                          column=REF_KEY_COL_NUM)).hyperlink = link
                sheet.row_dimensions[row_number].height = REF_CHOICE_HEADING_HEIGHT
            elif style == 'choice subheading':
                pad_cell: Cell = cast(Cell, sheet.cell(
                    row=row_number, column=REF_KEY_COL_NUM - 1))
                pad_cell.style = 'reco_ref_subattr'
                key_cell.style = 'reco_ref_subattr'
                value_cell.style = 'reco_ref_subattr'
                org_cell.style = 'reco_ref_subattr'
            # type_ignore_reason: incomplete typing
            apply_style(sheet.row_dimensions[row_number],  # type: ignore
                        REF_PAPER_STYLE)

    sheet.column_dimensions[RSTATUS_COL].width = RSTATUS_WIDTH
    cast(Cell, sheet.cell(
        row=1, column=RPAD_COL_NUM)).value = None  # make sure rpad col exists
    sheet.column_dimensions[RPAD_COL].width = RPAD_WIDTH
    sheet.column_dimensions[REF_KEY_COL].width = REF_KEY_WIDTH
    sheet.column_dimensions[REF_VALUE_COL].width = REF_VALUE_WIDTH
    sheet.column_dimensions[REF_VALUE_ORG_COL].width = REF_ORG_WIDTH


def _populate_choice_helper_sheet(book: Workbook,
                                  geno: RecombinantGenoDict,
                                  org: Dict[str, Any],
                                  edit_using__id: bool = False,
                                  edit_rows: Optional[int] = None,
                                  resource_name: Optional[str] = None
                                  ) -> Optional[Dict[Tuple[str, str], str]]:
    """
    Create a helper worksheet for selecting multiple choice values
    for _text fields.

    Each eligible field gets its own filterable Excel table containing
    the selection indicator, choice code, and localized full-text label.

    A formula generates a comma-separated list of selected choice codes
    for copying into the corresponding field in the resource worksheet.
    """
    helper_fields = []

    for chromo in geno['resources']:
        if (
            edit_using__id and edit_rows and resource_name and
            chromo['resource_name'] != resource_name
        ):
            continue
        resource_title = recombinant_language_text(chromo['title'])
        org_specifc_fields = chromo.get('org_specific_fields', [])
        choice_fields = recombinant_choice_fields(
            chromo['resource_name'], org_name=org.get('name', None) if org else None)
        for _field_num, field in template_cols_fields(chromo):
            if (
                field['datastore_type'] != '_text' or
                field['datastore_id'] not in choice_fields or
                not choice_fields[field['datastore_id']]
            ):
                continue
            field_title = recombinant_language_text(field['label']).strip()
            helper_fields.append((
                chromo['resource_name'],
                resource_title,
                field_title,
                field['datastore_id'],
                choice_fields[field['datastore_id']],
                field['datastore_id'] in org_specifc_fields
            ))

    if not helper_fields:
        return None

    sheet: Worksheet = book.create_sheet('choice_helper')
    sheet.sheet_view.showGridLines = False
    sheet.merge_cells('B1:E1')
    fill_cell(
        sheet, 1, 2,
        _('Choice Helper'),
        'reco_header'
    )
    sheet.row_dimensions[1].height = HEADER_HEIGHT
    cast(Cell, sheet.cell(row=1, column=1)).style = 'reco_header'

    sheet.merge_cells('B2:E2')
    fill_cell(
        sheet, 2, 2,
        _('Use the filters to find choices. Select ☑ beside each '
          'choice you want, then copy the generated code list into '
          'the corresponding field on the resource worksheet. '
          '("Paste Special > Unformatted Text" or Ctrl+Shift+V)'),
        'reco_ref_attr'
    )
    cast(Cell, sheet.cell(row=2, column=2)).alignment = Alignment(
        wrap_text=True, vertical='bottom')
    sheet.row_dimensions[2].height = 36

    sheet.merge_cells('A3:E3')
    row = 4
    current_resource = None
    org_label = org_title_lang_hack(org['title'])
    helper_links = {}
    for section_num, (chromo_name, resource_title,
                      field_title, datastore_id, choices,
                      org_specific) in enumerate(helper_fields, 1):
        if resource_title != current_resource:
            if current_resource is not None:
                row += 1
            sheet.merge_cells(f'B{row}:E{row}')
            rtitle_cell = cast(Cell, sheet.cell(row=row, column=2))
            rtitle_cell.value = resource_title
            rtitle_cell.style = 'reco_header'
            current_resource = resource_title
            cast(Cell, sheet.cell(row=row, column=1)).style = 'reco_header'
            row += 1
            sheet.merge_cells(f'A{row}:E{row}')  # spacer
            row += 1

        sheet.merge_cells(f'B{row}:E{row}')
        fill_cell(sheet, row, 2, '{0} ({1}){2}'.format(
            field_title, datastore_id,
            (_(' for %s') % org_label) if org_specific else ''), 'reco_header2')
        ftitle_cell = cast(Cell, sheet.cell(row=row, column=2))
        fstyle = dict(DEFAULT_REF_HEADER2_STYLE,
                      **geno.get('excel_header_style', {}))
        # type_ignore_reason: incomplete typing
        fstyle['Font'] = {'bold': True, 'size': 14}  # type: ignore
        apply_style(ftitle_cell, fstyle)
        helper_links[(chromo_name, datastore_id)] = (
            "#'choice_helper'!B{0}".format(row)
        )
        cast(Cell, sheet.cell(row=row, column=1)).style = 'reco_header2'
        row += 1
        sheet.merge_cells(f'A{row}:E{row}')  # spacer
        cast(Cell, sheet.cell(row=row, column=1)).style = 'reco_cheading'
        row += 1

        output_row = row
        fill_cell(sheet, output_row, 2, _('Generated code values'), 'reco_cheading')
        sheet.merge_cells(f'C{row}:E{row}')
        cast(Cell, sheet.cell(row=output_row, column=1)).style = 'reco_cheading'
        fill_cell(sheet, output_row, 3, '', 'reco_example')
        row += 1
        sheet.merge_cells(f'A{row}:E{row}')  # spacer
        cast(Cell, sheet.cell(row=row, column=1)).style = 'reco_cheading'
        row += 1

        header_row = row
        headers = [_('Select'), _('Code'), _('Full text')]

        cast(Cell, sheet.cell(row=header_row, column=1)).style = 'reco_cheading'
        for col_num, heading in enumerate(headers, 2):
            fill_cell(sheet, header_row, col_num, heading, 'reco_cheading')

        row += 1
        first_choice_row = row

        for code, label in choices:
            full_text = recombinant_language_text(label)
            cast(Cell, sheet.cell(row=row, column=1)).style = 'reco_example'
            fill_cell(sheet, row, 2, '☐', 'reco_example')
            cast(Cell, sheet.cell(row=row, column=2)).protection = Protection(
                locked=False)
            fill_cell(sheet, row, 3, str(code), 'reco_example')
            fill_cell(sheet, row, 4, str(full_text), 'reco_example')
            if row == first_choice_row:
                formula = f'=IF(B{row}="☑",C{row},"")'
            else:
                previous_row = row - 1
                formula = (
                    f'=IF(B{row}="☑",'
                    f'IF(E{previous_row}="",C{row},'
                    f'E{previous_row}&","&C{row}),'
                    f'E{previous_row})'
                )
            cast(Cell, sheet.cell(row=row, column=5)).value = formula
            row += 1
        last_choice_row = row - 1

        cast(Cell, sheet.cell(row=output_row, column=3)).value = '=E{0}'.format(
            last_choice_row)

        validation = DataValidation(type='list', formula1='"☐,☑"', allow_blank=False)
        validation.promptTitle = _('Select choice')
        validation.prompt = _('Choose ☑ to include this choice.')
        validation.errorTitle = _('Invalid selection')
        validation.error = _('Select either ☐ or ☑.')

        sheet.add_data_validation(validation)
        validation.add('B{0}:B{1}'.format(first_choice_row, last_choice_row))

        table = Table(
            displayName='ChoiceHelper{0}'.format(section_num),
            ref='B{0}:D{1}'.format(header_row, last_choice_row)
        )
        table.tableStyleInfo = TableStyleInfo(
            name='TableStyleMedium2',
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False
        )
        sheet.add_table(table)

        sheet.merge_cells(f'A{row}:E{row}')  # spacer
        row += 1
        sheet.merge_cells(f'A{row}:E{row}')  # spacer
        row += 1

    sheet.column_dimensions['A'].width = 3
    sheet.column_dimensions['B'].width = 14
    sheet.column_dimensions['C'].width = 22
    sheet.column_dimensions['D'].width = 75
    sheet.column_dimensions['E'].hidden = True

    # NOTE: as the choice tables have to be protected,
    #       the sorting in the AutoFilter context menu
    #       will not work. But filtering still works.
    sheet.protection.sheet = SHEET_PROTECTION
    sheet.protection.autoFilter = False

    return helper_links


def _populate_excel_e_sheet(sheet: Worksheet,
                            chromo: RecombinantChromoDict,
                            cranges: Dict[str, Any],
                            edit_using__id: bool = False):
    """
    Populate the "error" calculation excel worksheet.

    Horizontal:
        Column A: record error status
        Row 4: per-field error status

    Vertical:
        Row 4: record error status
        Column A: per-field error status

    Other cells are 1 for errors, 0 or blank for no errors or no value
    in the corresponding cell on the data entry sheet.
    """
    col = None
    last_error_field_num = None
    field_offset = 1 if edit_using__id else 0
    data_num_records = chromo.get('excel_data_num_rows',
                                  chromo.get('excel_data_num_records',
                                             DEFAULT_DATA_NUM_RECORDS))
    fields = list(template_cols_fields(chromo))
    field_nums = {
        field['datastore_id']: field_num
        for field_num, field in fields
    }
    for field_num, field in fields:
        _cell_row, cell_col = cell_layout(
            field_num + field_offset, 0, chromo['excel_vertical'])
        pk_field = field['datastore_id'] in chromo['datastore_primary_key']

        crange = cranges.get(field['datastore_id'])
        fmla = None
        if field['datastore_type'] == 'date':
            fmla = 'NOT(ISNUMBER({cell}+0))'
        elif field['datastore_type'] == 'int':
            fmla = 'NOT(IFERROR(INT({cell})=VALUE({cell}),FALSE))'
        elif field['datastore_type'] == 'year':
            fmla = (
                'NOT(IFERROR(AND(INT({{cell}})={{cell}},'
                '{{cell}}>={year_min},{{cell}}<={year_max}),FALSE))'
                ).format(
                    year_min=chromo.get('year_min', DEFAULT_YEAR_MIN),
                    year_max=chromo.get('year_max', DEFAULT_YEAR_MAX))
        elif field['datastore_type'] == 'numeric':
            fmla = 'NOT(ISNUMBER({cell}))'
        elif field['datastore_type'] == 'money':
            fmla = (
                'NOT(IFERROR(ROUND(VALUE({cell}),2)=VALUE({cell}),FALSE))')
        elif crange and field['datastore_type'] == '_text':
            # multiple comma-separated choices
            # validate by counting choices against matches
            # NOTE: use FIND instead of SEARCH for case sensitivity
            fmla = (
                'LEN(SUBSTITUTE({{cell}}," ",""))+1-SUMPRODUCT(--ISNUMBER('
                'FIND(","&{r}&",",SUBSTITUTE(","&{{cell}}&","," ",""))),'
                'LEN({r})+1)').format(r=crange)
        elif crange and field.get('excel_full_text_choices', False):
            # 'code:text'-style choices, accept 'code' and 'code:anything'
            fmla = (
                'COUNTIF({r},TRIM(LEFT({{cell}},FIND(":",{{cell}}&":")-1))&":*")=0'
                ).format(r=crange)
        elif crange:
            # single choice
            fmla = 'COUNTIF({r},TRIM({{cell}}))=0'.format(r=crange)

        max_chars = field.get('max_chars')
        if max_chars:
            if not fmla:
                fmla = 'LEN(TRIM({{cell}}))>{i}'.format(i=max_chars)
            else:
                fmla = 'OR({fmla},LEN(TRIM({{cell}}))>{i})'.format(fmla=fmla,
                                                                   i=max_chars)

        user_fmla = field.get('excel_error_formula')
        if user_fmla:
            if not fmla:
                fmla = 'FALSE()'
            fmla = user_fmla.replace('{default_formula}', '(' + fmla + ')')

        if field.get('excel_error_cell_filter_formula') and fmla:
            fmla = fmla.replace(
                '{cell}', '(' + field['excel_error_cell_filter_formula'] + ')')

        if pk_field:
            # repeated primary (composite) keys are errors
            pk_fmla = 'SUMPRODUCT(' + ','.join(
                "--(TRIM({field_range})=TRIM({field_cell}))".format(
                    field_range=field_range_ref(
                        chromo['resource_name'], pk_field_num,
                        chromo['excel_vertical'],
                        field_offset),
                    field_cell=field_cell_ref(
                        chromo['resource_name'], pk_field_num,
                        chromo['excel_vertical'],
                        field_offset))
                for pk_field_num, pk in fields
                if pk['datastore_id'] in chromo['datastore_primary_key']
            ) + ')>1'
            fmla = ('OR(' + fmla + ',' + pk_fmla + ')') if fmla else pk_fmla

        if not fmla:
            continue

        col = get_column_letter(cell_col)
        last_error_field_num = field_num

        fmla_keys = set(
            key for (_i, key, _i, _i) in string.Formatter().parse(fmla)
            if key != 'cell' and key != 'default_formula')
        fmla_values = {}

        cell = field_cell_ref(
            chromo['resource_name'], field_num,
            chromo['excel_vertical'],
            field_offset)
        fmla = '=NOT({cell}="")*(' + fmla + ')'
        for record_num in range(data_num_records):
            record_row, record_col = cell_layout(
                field_num + field_offset, record_num, chromo['excel_vertical'])
            num = (
                get_column_letter(record_col)
                if chromo['excel_vertical'] else record_row
            )
            if fmla_keys:
                fmla_values = {
                    datastore_id: field_cell_ref(
                        chromo['resource_name'], field_nums[datastore_id],
                        chromo['excel_vertical'], field_offset).format(num=num)
                    for datastore_id in fmla_keys
                    if datastore_id in field_nums
                }
            cell_ref = cell.format(num=num)
            try:
                cast(Cell, sheet.cell(row=record_row,
                                      column=record_col)).value = fmla.format(
                                          cell=cell_ref,
                                          num=num,
                                          **fmla_values)
            except KeyError:
                assert 0, (fmla, fmla_values)

        status_row, status_col = CSTATUS_ROW, cell_col
        status_formula = (
            '=IFERROR(MATCH(TRUE,INDEX({col}{row1}:{col}{rowN}<>0,),)+{row0},0)'
            .format(
                col=get_column_letter(cell_col),
                row1=DATA_FIRST_ROW,
                row0=DATA_FIRST_ROW - 1,
                rowN=DATA_FIRST_ROW + data_num_records - 1
            )
        )
        if chromo['excel_vertical']:
            status_row, status_col = field_position(field_num, True, field_offset)
            status_col = RSTATUS_COL_NUM
            status_formula = (
                '=IFERROR(MATCH(TRUE,INDEX({col1}{row}:{colN}{row}<>0,),)'
                '+{col0},0)'.format(
                    col1=DATA_FIRST_COL,
                    colN=get_column_letter(
                        DATA_FIRST_COL_NUM + data_num_records - 1
                    ),
                    row=status_row,
                    col0=DATA_FIRST_COL_NUM - 1
                )
            )

        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = (
            status_formula)

    if col is None or last_error_field_num is None:
        return  # no errors to report on!

    for record_num in range(data_num_records):
        status_row, status_col = record_status_cell(
            record_num, chromo['excel_vertical'])
        record_row = status_row
        last_field_col = get_column_letter(DATA_FIRST_COL_NUM + last_error_field_num)
        formula = (
            '=IFERROR(MATCH(TRUE,INDEX({colA}{row}:{colZ}{row}<>0,),)'
            '+{col0},0)'
        ).format(
            colA=DATA_FIRST_COL,
            colZ=last_field_col,
            col0=DATA_FIRST_COL_NUM - 1,
            row=record_row
        )
        if chromo['excel_vertical']:
            record_col = get_column_letter(status_col)
            last_field_row = DATA_FIRST_ROW + last_error_field_num
            formula = (
                '=IFERROR(MATCH(TRUE,INDEX({col}{row1}:{col}{rowN}<>0,),)'
                '+{row0},0)'
            ).format(
                col=record_col,
                row1=DATA_FIRST_ROW,
                rowN=last_field_row,
                row0=DATA_FIRST_ROW - 1
            )

        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = formula


def _populate_excel_r_sheet(sheet: Worksheet,
                            chromo: RecombinantChromoDict,
                            edit_using__id: bool = False):
    """
    Populate the "required" calculation excel worksheet.

    Horizontal:
        Column A: record required-error status
        Column B: whether the record contains data
        Row 4: per-field required-error status

    Vertical:
        Row 4: record required-error status
        Row 5: whether the record contains data
        Column A: per-field required-error status

    Other cells are 1 for required fields, 0 or blank for
    no value or not required fields in the corresponding
    data entry cell.
    """
    last_required_field_num = None
    field_offset = 1 if edit_using__id else 0
    data_num_records = chromo.get('excel_data_num_rows',
                                  chromo.get('excel_data_num_records',
                                             DEFAULT_DATA_NUM_RECORDS))
    fields = list(template_cols_fields(chromo))
    field_nums = {
        field['datastore_id']: field_num
        for field_num, field in fields
    }
    for field_num, field in fields:
        fmla = field.get('excel_required_formula')
        pk_field = field['datastore_id'] in chromo['datastore_primary_key']

        if fmla:
            fmla = '={has_data}*({cell}="")*(' + fmla + ')'
        elif pk_field or field.get('excel_required', False):
            fmla = '={has_data}*({cell}="")'
        else:
            continue

        last_required_field_num = field_num

        fmla_keys = set(
            key for (_i, key, _i, _i) in string.Formatter().parse(fmla)
            if key != 'cell' and key != 'has_data')
        fmla_values = {}

        cell = field_cell_ref(chromo['resource_name'], field_num,
                              chromo['excel_vertical'], field_offset)

        for record_num in range(data_num_records):
            record_row, record_col = cell_layout(
                field_num + field_offset, record_num, chromo['excel_vertical'])
            num = (
                get_column_letter(record_col)
                if chromo['excel_vertical'] else record_row
            )
            if fmla_keys:
                fmla_values = {
                    datastore_id: field_cell_ref(
                        chromo['resource_name'], field_nums[datastore_id],
                        chromo['excel_vertical'],
                        field_offset).format(num=num)
                    for datastore_id in fmla_keys
                    if datastore_id in field_nums
                }
            cell_ref = cell.format(num=num)
            has_data_ref = (
                '{col}{row}'.format(
                    col=get_column_letter(record_col),
                    row=EXAMPLE_ROW
                )
                if chromo['excel_vertical'] else
                '{col}{{num}}'.format(col=RPAD_COL)
            )
            if not chromo['excel_vertical']:
                has_data_ref = has_data_ref.format(num=record_row)

            try:
                cast(Cell, sheet.cell(row=record_row, column=record_col)).value = \
                    fmla.format(
                        cell=cell_ref,
                        has_data=has_data_ref,
                        **fmla_values)
            except KeyError:
                assert 0, (fmla, fmla_values)

        # Per-field required-error status
        status_row, status_col = CSTATUS_ROW, DATA_FIRST_COL_NUM + field_num
        status_formula = (
            '=IFERROR(MATCH(TRUE,INDEX({col}{row1}:{col}{rowN}<>0,),)'
            '+{row0},0)'
        ).format(
            col=get_column_letter(status_col),
            row1=DATA_FIRST_ROW,
            row0=DATA_FIRST_ROW - 1,
            rowN=DATA_FIRST_ROW + data_num_records - 1
        )
        if chromo['excel_vertical']:
            status_row, status_col = field_position(field_num, True, field_offset)
            status_col = RSTATUS_COL_NUM
            status_formula = (
                '=IFERROR(MATCH(TRUE,INDEX({col1}{row}:{colN}{row}<>0,),)'
                '+{col0},0)'
            ).format(
                col1=get_column_letter(DATA_FIRST_COL_NUM),
                colN=get_column_letter(
                    DATA_FIRST_COL_NUM + data_num_records - 1
                ),
                row=status_row,
                col0=DATA_FIRST_COL_NUM - 1)
        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = \
            status_formula

    if last_required_field_num is None:
        return  # no required columns

    # Per-record has-data calculation
    for record_num in range(data_num_records):
        status_row, status_col = record_status_cell(record_num,
                                                    chromo['excel_vertical'])
        status_col = DATA_FIRST_COL_NUM + record_num if \
            chromo['excel_vertical'] else RPAD_COL_NUM
        formula = (
            "=SUMPRODUCT(LEN('{sheet}'!{colA}{row}:{colZ}{row}))>0"
        ).format(
            sheet=chromo['resource_name'],
            colA=DATA_FIRST_COL,
            colZ=get_column_letter(
                DATA_FIRST_COL_NUM + len(fields) - 1
            ),
            row=status_row
        )
        if chromo['excel_vertical']:
            record_col = get_column_letter(status_col)
            status_row = EXAMPLE_ROW
            formula = (
                "=SUMPRODUCT(LEN('{sheet}'!{col}{row1}:{col}{rowN}))>0"
            ).format(
                sheet=chromo['resource_name'],
                col=record_col,
                row1=DATA_FIRST_ROW,
                rowN=DATA_FIRST_ROW + len(fields) - 1
            )
        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = formula

    # Per-record required-error status
    for record_num in range(data_num_records):
        status_row, status_col = record_status_cell(record_num,
                                                    chromo['excel_vertical'])
        formula = (
            '=IFERROR(MATCH(TRUE,INDEX({colA}{row}:{colZ}{row}<>0,),)'
            '+{col0},0)'
        ).format(
            colA=DATA_FIRST_COL,
            colZ=get_column_letter(
                DATA_FIRST_COL_NUM + last_required_field_num
            ),
            col0=DATA_FIRST_COL_NUM - 1,
            row=status_row
        )
        if chromo['excel_vertical']:
            record_col = get_column_letter(status_col)
            formula = (
                '=IFERROR(MATCH(TRUE,INDEX({col}{row1}:{col}{rowN}<>0,),)'
                '+{row0},0)'
            ).format(
                col=record_col,
                row1=DATA_FIRST_ROW,
                rowN=DATA_FIRST_ROW + last_required_field_num,
                row0=DATA_FIRST_ROW - 1
            )
        cast(Cell, sheet.cell(row=status_row, column=status_col)).value = formula


def fill_cell(sheet: Worksheet,
              row: int,
              column: int,
              value: Any,
              style: Union[str, Dict[str, Any]]):
    """
    :param sheet: worksheet
    :param row: 1-based row number
    :param column: 1-based column number
    :param value: value to store (unicode, int, date, ..)
    :param style: style name as string or dict for apply_style
    :return: None
    """
    c: Cell = cast(Cell, sheet.cell(row=row, column=column))
    if isinstance(value, str):
        value = value.replace('\n', '\r\n')
    c.value = value
    if isinstance(style, str):
        c.style = style
    else:
        apply_style(c, style)


def build_named_style(book: Workbook,
                      name: str,
                      config: Dict[str, Any]):
    """
    :param book: workbook to assign style
    :param name: style name
    :param config: dict with style configuration
    :return: None
    """
    style = NamedStyle(name=name)
    apply_style(style, config)
    book.add_named_style(style)


def apply_style(target: Union[Cell, NamedStyle],
                config: Dict[str, Any]):
    """
    apply style from config to target

    currently supports PatternFill, Font, Alignment
    :param target: object to assign
    :param config:
    """
    pattern_fill = config.get('PatternFill')
    if pattern_fill:
        target.fill = PatternFill(**pattern_fill)
    font = config.get('Font')
    if font:
        target.font = Font(**font)
    alignment = config.get('Alignment')
    if alignment:
        target.alignment = Alignment(**alignment)


def org_title_lang_hack(title: str):
    """
    Canada site is using title to store "{en title name} | {fr title name}"
    this hack displays the correct one (one day soon we'll fix this, promise)
    """
    try:
        lang = h.lang()
    except (TypeError, RuntimeError):  # RuntimeError for outside flask request context
        lang = 'en'
    if lang == 'fr':
        return title.split(' | ')[-1]
    return title.split(' | ')[0]


def template_cols_fields(chromo: RecombinantChromoDict):
    ''' (col_num, field) ... for fields in template'''
    return enumerate(
        (f for f in chromo['fields'] if f.get(
            'import_template_include', True) and not f.get(
                'published_resource_computed_field')), 0)


def _calc_sheet_ref(sheet_prefix: str,
                    resource_num: int,
                    row: int,
                    col: int) -> str:
    """
    Return a direct relative reference to an e/r calculation cell.
    """
    cell = '{0}{1}'.format(get_column_letter(col), row)
    return "'{0}{1}'!{2}".format(sheet_prefix, resource_num, cell)


def _add_conditional_formatting(sheet: Worksheet,
                                chromo: RecombinantChromoDict,
                                resource_num: int,
                                error_style: Dict[str, Any],
                                required_style: Dict[str, Any],
                                data_num_records: int):
    '''
    Error and required cell hilighting based on e/r sheets
    '''
    error_fill = PatternFill(
        bgColor=error_style['PatternFill']['fgColor'],
        **error_style['PatternFill'])
    error_font = Font(**error_style['Font'])
    required_fill = PatternFill(
        bgColor=required_style['PatternFill']['fgColor'],
        **required_style['PatternFill'])
    required_font = Font(**required_style['Font'])

    num_fields = len(list(template_cols_fields(chromo)))

    # Field status cells
    field_status_range = (
        f'{DATA_FIRST_COL}{CSTATUS_ROW}:'
        f'{get_column_letter(DATA_FIRST_COL_NUM + num_fields - 1)}'
        f'{CSTATUS_ROW}'
    )
    # Record status cells
    record_status_range = (
        f'{RSTATUS_COL}{DATA_FIRST_ROW}:'
        f'{RSTATUS_COL}{DATA_FIRST_ROW + data_num_records - 1}'
    )

    if chromo['excel_vertical']:
        # Field status cells
        field_status_range = (
            f'{RSTATUS_COL}{DATA_FIRST_ROW}:'
            f'{RSTATUS_COL}{DATA_FIRST_ROW + num_fields - 1}'
        )
        # Record status cells
        record_status_range = (
            f'{DATA_FIRST_COL}{CSTATUS_ROW}:'
            f'{get_column_letter(DATA_FIRST_COL_NUM + data_num_records - 1)}'
            f'{CSTATUS_ROW}'
        )

    for status_range in (field_status_range, record_status_range):
        # Check the record-level error/required summaries.
        min_col, min_row, _, _ = range_boundaries(status_range)
        min_col = cast(int, min_col)
        min_row = cast(int, min_row)
        error_status = _calc_sheet_ref('e', resource_num, min_row, min_col)
        required_status = _calc_sheet_ref('r', resource_num, min_row, min_col)

        sheet.conditional_formatting.add(
            status_range,
            FormulaRule(
                [f'AND({error_status}=0,{required_status}>0)'],
                stopIfTrue=True,
                fill=required_fill,
                font=required_font
            )
        )

        sheet.conditional_formatting.add(
            status_range,
            FormulaRule(
                [f'AND(ISNUMBER({error_status}),{error_status}>0)'],
                stopIfTrue=True,
                fill=error_fill,
                font=error_font
            )
        )

    # Individual data-cell errors and required-field indicators.
    data_range = (
        f'{DATA_FIRST_COL}{DATA_FIRST_ROW}:'
        f'{get_column_letter(DATA_FIRST_COL_NUM + num_fields - 1)}'
        f'{DATA_FIRST_ROW + data_num_records - 1}'
    )
    if chromo['excel_vertical']:
        data_range = (
            f'{DATA_FIRST_COL}{DATA_FIRST_ROW}:'
            f'{get_column_letter(DATA_FIRST_COL_NUM + data_num_records - 1)}'
            f'{DATA_FIRST_ROW + num_fields - 1}'
        )

    min_col, min_row, _, _ = range_boundaries(data_range)
    min_col = cast(int, min_col)
    min_row = cast(int, min_row)
    error_cell = _calc_sheet_ref('e', resource_num, min_row, min_col)
    required_cell = _calc_sheet_ref('r', resource_num, min_row, min_col)

    sheet.conditional_formatting.add(
        data_range,
        FormulaRule(
            [f'AND(ISNUMBER({error_cell}),{error_cell}>0)'],
            stopIfTrue=True,
            fill=error_fill,
            font=error_font
        )
    )

    sheet.conditional_formatting.add(
        data_range,
        FormulaRule(
            [f'{required_cell}>0'],
            stopIfTrue=True,
            fill=required_fill,
            font=required_font
        )
    )


def _markdown_to_excel(value: Optional[str] = None) -> str:
    """
    Converts string to markdown, and then to Excel friendly text.
    """
    if not value:
        return ''
    html_parser = BeautifulSoup(h.render_markdown(value), 'html.parser')

    def extract(_element: Union[BeautifulSoup, Tag]):
        result = []
        for child in _element.children:
            if isinstance(child, NavigableString):
                result.append(re.sub(r'\s+', ' ', str(child)))
            elif isinstance(child, Tag):
                if child.name == 'br':
                    result.append(' ')
                elif child.name in ('ul', 'ol'):
                    items = []
                    for _i, _li in enumerate(child.find_all('li', recursive=False), 1):
                        prefix = f'{_i}. ' if child.name == 'ol' else '• '
                        items.append(prefix + _li.get_text(' ', strip=True))
                    result.append('\n'.join(items) + '\n\n')
                elif child.name == 'li':
                    result.append(extract(child))
                elif child.name in ('p', 'div'):
                    result.append(child.get_text(' ', strip=True) + '\n\n')
                elif child.name == 'blockquote':
                    result.append(f'> {extract(child)}\n')
                elif child.name in ('strong', 'b', 'em', 'i', 'code'):
                    result.append(extract(child))
                elif child.name == 'a':
                    text = extract(child)
                    href = child.get('href')
                    result.append(f'{text} ({href})' if href and
                                  text != href else text)
                else:
                    result.append(extract(child))
        return ''.join(result)
    result = extract(html_parser)
    result = re.sub(r'[ \t]+', ' ', result)
    result = re.sub(r' *\n *', '\n', result)
    result = re.sub(r'\n{3,}', '\n\n', result)
    return result.strip()
