from io import BytesIO

import pandas as pd
import teradatasql
from fastapi import HTTPException
from fastapi.responses import Response
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


RCOA_SBP_REPORT_LOGS_TABLE = "DT_SDMT_UBL.RCOA_SBP_REPORT"
REPORT_LOGS_FILE_NAME = "RCOA_SBP_REPORT_LOGS.xlsx"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _report_logs_xlsx_bytes(rows, columns):
    dataframe = pd.DataFrame.from_records(rows, columns=columns)
    workbook_buffer = BytesIO()

    with pd.ExcelWriter(workbook_buffer, engine="openpyxl") as writer:
        dataframe.to_excel(writer, index=False, sheet_name="RCOA Report Logs")
        worksheet = writer.sheets["RCOA Report Logs"]
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

        for cell in worksheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(fill_type="solid", fgColor="123B5D")

        for column_number, column_cells in enumerate(
            worksheet.iter_cols(1, worksheet.max_column),
            start=1,
        ):
            longest_value = max(
                (len(str(cell.value)) for cell in column_cells if cell.value is not None),
                default=10,
            )
            worksheet.column_dimensions[get_column_letter(column_number)].width = min(
                max(longest_value + 2, 12),
                42,
            )

    workbook_buffer.seek(0)
    return workbook_buffer.getvalue()


def generate_rcoa_report_logs(conn):
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute(f"SELECT * FROM {RCOA_SBP_REPORT_LOGS_TABLE}")
        rows = cursor.fetchall()
        if not rows:
            raise HTTPException(
                status_code=404,
                detail={
                    "message": "The end-reporting procedure did not generate any RCOA report logs.",
                },
            )
        columns = [column[0] for column in (cursor.description or [])]
        content = _report_logs_xlsx_bytes(rows, columns)
    except HTTPException:
        raise
    except teradatasql.DatabaseError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Could not read the RCOA report logs from Teradata.",
            },
        ) from exc
    except teradatasql.Error as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Could not connect to Teradata for the RCOA report logs.",
            },
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Could not generate the RCOA report workbook.",
            },
        ) from exc
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass

    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{REPORT_LOGS_FILE_NAME}"'},
    )
