import teradatasql
from fastapi import HTTPException

from .date_rules import validate_reporting_date


def _commit(conn):
    commit = getattr(conn, "commit", None)
    if callable(commit):
        commit()


def _normalize_user_id(user_id: object) -> str:
    if isinstance(user_id, bool) or not isinstance(user_id, (int, str)):
        raise HTTPException(status_code=422, detail="user_id must be an integer or a username")
    value = str(user_id).strip()
    if not value:
        raise HTTPException(status_code=422, detail="user_id must be an integer or a username")
    return value.replace("'", "''")


def _run_reporting_procedure(procedure: str, date: str, user_id: object, conn):
    normalized_date = validate_reporting_date(date)
    normalized_user_id = _normalize_user_id(user_id)
    cursor = None
    try:
        cursor = conn.cursor()
        query = f"CALL {procedure}('{normalized_date}','{normalized_user_id}')"
        cursor.execute(query)
        _commit(conn)
    except teradatasql.Error as e:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "permission denied",
                "message": "The current user does not have privileges to call the procedure",
            },
        ) from e
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"unexpected error: {str(e)}") from e
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
    return 1


def start_reporting(date: str, user_id: str, conn):
    return _run_reporting_procedure("DT_Sdmt_ubl.SP_RCOA", date, user_id, conn)


def end_reporting(date: str, user_id: str, conn):
    return _run_reporting_procedure("DT_SDMT_UBL.RCOA_SBP_REPORT_SP", date, user_id, conn)
