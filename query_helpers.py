# query_helpers.py
import datetime
import json
import math
import structlog
import sys

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from typing import Callable
from inspect import signature, Parameter

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from sqlalchemy import Connection, Result, RowMapping
from sqlalchemy.orm import declarative_base, Session
from sqlalchemy.sql import text
from sqlalchemy.sql.elements import TextClause

# Initialize logger
log = structlog.get_logger(__name__)

Base = declarative_base()


def get_environment_timeout(default_timeout: int) -> int:
    """Get timeout value optimized for current environment"""
    import os

    # Check if running in Lambda
    is_lambda = (
        os.getenv("AWS_LAMBDA_FUNCTION_NAME") is not None or
        os.getenv("AWS_EXECUTION_ENV") is not None or
        os.getenv("LAMBDA_RUNTIME_DIR") is not None
    )

    if is_lambda:
        # Lambda needs longer timeouts for complex queries
        return min(default_timeout, 100)  # Increased cap to 300 seconds (5 minutes) for Lambda
    else:
        # Local development can use longer timeouts
        return default_timeout


def month_to_number(month_abbr: str) -> int:
    if not isinstance(month_abbr, str) or not month_abbr.strip():
        # Raise instead of returning None to force a check
        raise ValueError("Month abbreviation cannot be empty.")
    month_abbr = month_abbr.strip()

    # Extended dictionary to include full month names
    month_dict = {
        "jan": 1,
        "january": 1,
        "feb": 2,
        "february": 2,
        "mar": 3,
        "march": 3,
        "apr": 4,
        "april": 4,
        "may": 5,
        "jun": 6,
        "june": 6,
        "jul": 7,
        "july": 7,
        "aug": 8,
        "august": 8,
        "sep": 9,
        "september": 9,
        "oct": 10,
        "october": 10,
        "nov": 11,
        "november": 11,
        "dec": 12,
        "december": 12,
    }

    # Handle numeric input
    if month_abbr.isdigit():
        month_num = int(month_abbr)
        if 1 <= month_num <= 12:
            return month_num
        else:
            raise ValueError("Numeric month_abbr must be in the range 01 to 12.")

    # Convert to lowercase for case-insensitive comparison
    month_abbr_lower = month_abbr.lower()
    # Lookup the month abbreviation in the dictionary
    if month_abbr_lower not in month_dict:
        raise ValueError(f"Invalid month abbreviation or name: '{month_abbr}'.")

    return month_dict[month_abbr_lower]


def execute_query(
    query: str,
    connection: Connection,
    parameters: Optional[Dict] = None,
    error_message: str = "Error when executing query",
    timeout: int = 20,  # Default timeout in seconds
) -> Result:
    sql = text(query)
    try:
        # Apply execution options with environment-aware timeout
        env_timeout = get_environment_timeout(timeout)
        connection = connection.execution_options(timeout=env_timeout)

        # Execute the query with or without parameters
        result = (
            connection.execute(sql, parameters)
            if parameters
            else connection.execute(sql)
        )
        return result
    except Exception as e:
        log.error(f"{error_message}", exc_info=e)
        raise HTTPException(status_code=500, detail=error_message)


def execute_single_return_query(
    query: Union[str, TextClause],
    db: Session,
    parameters: Optional[dict] = None,
    error_message: str = "Error when returning result",
    query_timeout: int = 15,  # Added timeout parameter with 15 second default
) -> Dict[str, Any]:  # Changed RowMapping to Dict[str, Any]
    query = text(query) if isinstance(query, str) else query
    try:
        # Apply execution options with environment-aware timeout
        env_timeout = get_environment_timeout(query_timeout)
        execution_options = {"timeout": env_timeout}

        if parameters:
            result = db.execute(query, parameters, execution_options=execution_options).mappings().fetchone()
        else:
            result = db.execute(query, execution_options=execution_options).mappings().fetchone()

        if result:
            # Convert NaN to None for JSON compatibility
            processed_result = {
                k: (None if isinstance(v, float) and math.isnan(v) else v)
                for k, v in result.items()
            }
            return processed_result
        else:
            return {}
    except Exception as e:
        log.error("Error executing single return query", exc_info=e)
        raise HTTPException(status_code=500, detail=error_message)


def execute_tuple_return_query(
    query_method: Callable,
    db: Session,
    parameters: Optional[Dict] = None,
    args: Optional[Dict] = None,
) -> list[Any]:
    api_output_type: str = "labels"
    api_output_type_total: str = "data"
    if args is None:
        args = {}
    try:
        # Check if query_method accepts arguments
        sig = signature(query_method)
        accepts_args = any(
            param.default == Parameter.empty and param.kind != Parameter.VAR_KEYWORD
            for param in sig.parameters.values()
        )

        # Prepare arguments if the method accepts them
        if accepts_args:
            if parameters:
                args = {
                    "api_output_type": api_output_type,
                    "api_output_type_total": api_output_type_total,
                }
                query = text(query_method(**args))
            else:
                if args is None:
                    args = {}
                args.update(
                    {
                        "api_output_type": api_output_type,
                        "api_output_type_total": api_output_type_total,
                    }
                )
                query = text(query_method(**args))
        else:
            # If method doesn't accept arguments, call it without args
            query = text(query_method())

        # Execute query with or without parameters
        if parameters:
            results = db.execute(query, parameters).mappings().fetchall()
        else:
            results = db.execute(query).mappings().fetchall()

        if results is not None and results != []:
            # Check if results contain 'labels' column before sorting
            if results and "labels" in results[0].keys():
                return sorted(results, key=lambda x: x["labels"], reverse=False)
            return list(results)  # Return unsorted results if no 'labels' column
        else:
            return []
    except Exception as e:
        log.error("Error executing tuple return query", exc_info=e)
        raise HTTPException(status_code=500, detail="Error when returning result")


def _estimate_response_size(result: Sequence[RowMapping], columns: Optional[List[str]] = None) -> int:
    """
    Efficiently estimate the serialized size of the response.

    Args:
        result: The query result data
        columns: Optional column list

    Returns:
        Estimated size in bytes
    """
    if not result:
        return 0

    # For small datasets, calculate exact size
    if len(result) <= 10:
        response_data = {"columns": columns, "data": list(result)} if columns else list(result)
        try:
            return len(json.dumps(response_data, default=str).encode('utf-8'))
        except (TypeError, ValueError):
            # Fallback to sys.getsizeof if JSON serialization fails
            return sys.getsizeof(response_data)

    # For larger datasets, estimate based on sample
    sample_size = min(5, len(result))
    sample_data = {"columns": columns, "data": list(result[:sample_size])} if columns else list(result[:sample_size])

    try:
        sample_json_size = len(json.dumps(sample_data, default=str).encode('utf-8'))
        # Estimate total size with some overhead for JSON structure
        estimated_size = int((sample_json_size / sample_size) * len(result) * 1.1)
        return estimated_size
    except (TypeError, ValueError):
        # Fallback estimation using sys.getsizeof
        sample_memory_size = sys.getsizeof(sample_data)
        return int((sample_memory_size / sample_size) * len(result) * 1.2)


def execute_table_return_query(
    query: str | TextClause,
    db: Session,
    columns: Optional[List[str]] = None,
    error_message: str = "Error when returning result",
    parameters: Optional[Dict] = None,
    sorting: Optional[List[Dict[str, Any]]] = None,
    query_timeout: int = 20,  # Added timeout parameter with 20 second default
    max_rows: int = 10000,    # Added max rows parameter to limit large result sets
    max_response_size_mb: int = 6,  # Maximum response size in MB
) -> dict[str, Sequence[RowMapping] | list[str]] | Sequence[RowMapping]:
    try:
        query = text(query) if isinstance(query, str) else query

        # Apply execution options with environment-aware timeout and row limit
        env_timeout = get_environment_timeout(query_timeout)
        execution_options = {"timeout": env_timeout}

        # Execute query with options
        result = db.execute(query, parameters, execution_options=execution_options).mappings().fetchall()

        if result is None:
            raise HTTPException(status_code=500, detail=error_message)

        # Check response size before any expensive operations
        max_size_bytes = max_response_size_mb * 1024 * 1024  # Convert MB to bytes
        estimated_size = _estimate_response_size(result, columns)

        if estimated_size > max_size_bytes:
            log.warning(
                "Response size exceeds limit",
                estimated_size_mb=round(estimated_size / (1024 * 1024), 2),
                max_size_mb=max_response_size_mb,
                row_count=len(result)
            )
            raise HTTPException(
                status_code=413,
                detail=f"Response size ({round(estimated_size / (1024 * 1024), 1)}MB) exceeds maximum allowed size ({max_response_size_mb}MB). Please refine your query to return fewer rows."
            )

        if sorting:
            def sort_key(row):
                key_parts = []
                for sort_instruction in reversed(sorting):
                    col_id = sort_instruction["id"]
                    value = row[col_id]  # RowMapping access is case-insensitive
                    is_none = value is None
                    sort_value = value.lower() if isinstance(value, str) else value
                    key_parts.append((is_none, sort_value))
                return tuple(key_parts)

            reverse_sort = sorting[0].get("desc", False) if sorting else False

            result = sorted(
                result,
                key=sort_key,
                reverse=reverse_sort,  # Apply reverse based on the primary sort direction
            )

        return {"columns": columns, "data": result} if columns else result

    except HTTPException:
        raise
    except Exception as e:
        log.error("Error executing table return query", exc_info=e)
        raise HTTPException(status_code=500, detail=error_message)


def execute_list_return_query(
    query: str,
    connection: Connection,
    parameters: Optional[Dict] = None,
    error_message: str = "Error when returning result",
) -> Sequence[RowMapping]:
    try:
        results = (
            execute_query(query, connection, parameters, error_message)
            .mappings()
            .fetchall()
        )
        return results
    except Exception as e:
        log.error("Error executing list return query", exc_info=e)
        raise HTTPException(status_code=500, detail="Error when returning result")


def execute_line_graph_query(
    query: Union[str, Callable[..., str]],
    db: Session,
    error_message: str = "Error when returning result",
    parameters: Optional[Dict] = None,
    query_timeout: int = 15,  # Added timeout parameter with 15 second default
) -> Sequence[RowMapping]:
    args = {"x_category": "category", "y_value": "value"}
    if callable(query):
        query_str = query(**args)  # call the function
    else:
        query_str = query
    stmt = text(query_str)
    try:
        # Apply execution options with environment-aware timeout
        env_timeout = get_environment_timeout(query_timeout)
        execution_options = {
            "timeout": env_timeout
        }

        if parameters:
            result = db.execute(stmt, parameters, execution_options=execution_options).mappings().fetchall()
            if result is None:
                raise HTTPException(status_code=500, detail=error_message)
        else:
            result = db.execute(stmt, execution_options=execution_options).mappings().fetchall()
            if result is None:
                raise HTTPException(status_code=500, detail=error_message)
        return result
    except Exception as e:
        log.error("Error executing line graph query", exc_info=e)
        raise HTTPException(status_code=500, detail=error_message)


def generate_12_month_period(
    year: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    if year is None or year == "Recent Year":
        start_date = None
        end_date = None
    else:
        start_date = datetime.datetime(int(year), 1, 1).strftime("%Y-%m-%d")
        end_date = datetime.datetime(int(year), 12, 31).strftime("%Y-%m-%d")
    return start_date, end_date


def generate_preceding_12_month_period(
    year: str | int, month: str | int
) -> tuple[str, str]:
    end_date = datetime.datetime(int(year), int(month), 1)
    start_date = datetime.datetime(int(year), int(month), 1) - relativedelta(months=12)
    start_date_str = start_date.strftime("%Y-%m-%d")
    end_date_str = end_date.strftime("%Y-%m-%d")
    return start_date_str, end_date_str


def generate_1_month_period(
    year: str, month: str | int
) -> tuple[str, str] | tuple[None, None]:
    if year and month:
        try:
            start_date = datetime.datetime(year=int(year), month=int(month), day=1)
            end_date = start_date + relativedelta(months=1) - datetime.timedelta(days=1)
            return start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")
        except ValueError:
            return None, None
    else:
        return None, None


def get_quarter_start_month(month: int) -> int:
    # Mapping month to quarter start month
    if 1 <= month <= 3:
        return 1  # January
    elif 4 <= month <= 6:
        return 4  # April
    elif 7 <= month <= 9:
        return 7  # July
    elif 10 <= month <= 12:
        return 10  # October
    else:
        raise ValueError("Invalid month value")


def generate_quarter_start_date(date: datetime.datetime) -> datetime.datetime:
    return datetime.datetime(
        year=date.year, month=get_quarter_start_month(date.month), day=1
    )


def generate_1_quarter_period(
    year: Optional[str], month: Optional[Union[str, int]]
) -> Tuple[Optional[str], Optional[str]]:
    if not year or not month:
        return None, None
    try:
        month_int = int(month)
        start_month = get_quarter_start_month(month_int)  # guaranteed int or raises
        start_date = datetime.datetime(year=int(year), month=start_month, day=1)
        if start_month == 1:
            end_date = datetime.datetime(year=int(year), month=3, day=31)
        elif start_month == 4:
            end_date = datetime.datetime(year=int(year), month=6, day=30)
        elif start_month == 7:
            end_date = datetime.datetime(year=int(year), month=9, day=30)
        else:  # start_month == 10
            end_date = datetime.datetime(year=int(year), month=12, day=31)

        return start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")
    except ValueError:
        return None, None


def one_month_dict_args(
    year: str | None, month: str | None
) -> dict[str, Any] | dict[str, None]:
    if year and month:
        month_number = (
            month_to_number(month) if not str(month).isdigit() else int(month)
        )
        if month_number is None:
            return {"start_date": None, "end_date": None}
        start_date, end_date = generate_1_month_period(year, month_number)
        return {
            "start_date": start_date,
            "end_date": end_date,
        }
    else:
        return {
            "start_date": None,
            "end_date": None,
        }


def one_year_dict_args(year: str | None) -> dict[str, Any] | dict[str, None]:
    if year and year != "Recent Year":
        start_date, end_date = generate_12_month_period(year)
        return {
            "start_date": start_date,
            "end_date": end_date,
        }
    else:
        return {
            "start_date": None,
            "end_date": None,
        }


def twelve_month_dict_args(
    year: Optional[str], month: Optional[str]
) -> Union[Dict[str, Any], Dict[str, None]]:
    """
    Generates a dictionary containing start and end dates for a 12-month period based on the given year and month.

    Args:
        year: The year as a string (e.g., "2023").
        month: The month as a string (e.g., "January" or "1").

    Returns:
        A dictionary with "start_date" and "end_date" keys, or a dictionary with None values if the year is invalid.
    """
    if year and year not in ["Recent Year", "12 Months"]:
        validated_month: Optional[Union[str, int]] = None

        if month:
            validated_month = int(month) if month.isdigit() else month_to_number(month)

        if validated_month:
            start_date, end_date = generate_preceding_12_month_period(
                year, validated_month
            )
        else:
            start_date, end_date = generate_12_month_period(year)

        return {"start_date": start_date, "end_date": end_date}
    else:
        return {"start_date": None, "end_date": None}


def one_quarter_dict_args(
    year: str | None, month: str | None
) -> dict[str, Any] | dict[str, None]:
    if year and month:
        month_number = (
            month_to_number(month) if not str(month).isdigit() else int(month)
        )
        if month_number is None:
            return {"start_date": None, "end_date": None}
        start_date, end_date = generate_1_quarter_period(year, month_number)
        return {
            "start_date": start_date,
            "end_date": end_date,
        }
    else:
        return {
            "start_date": None,
            "end_date": None,
        }


def get_previous_month_year(year, month):
    if not year or not month:
        return None, None
    try:
        month_num = int(month) if month.isdigit() else month_to_number(month)
    except ValueError:
        return None, None  # or raise, depending on your design

    if month_num is None:
        raise ValueError("Invalid month value: cannot subtract from None")

    if month_num == 1:
        year = str(int(year) - 1)
        month = "12"
    else:
        month = str(month_num - 1)

    return year, month


def get_previous_start_of_quarter(year, month):
    if year and month:
        # Convert month to number if it's a string name
        if not month.isdigit():
            month_num = month_to_number(month)
        else:
            month_num = int(month)

        # Determine the start month of the current quarter
        if month_num in [1, 2, 3]:  # Q1
            previous_quarter_month = 10  # Previous quarter is Q4
            year = str(int(year) - 1)  # Previous year
        elif month_num in [4, 5, 6]:  # Q2
            previous_quarter_month = 1  # Previous quarter is Q1
        elif month_num in [7, 8, 9]:  # Q3
            previous_quarter_month = 4  # Previous quarter is Q2
        else:  # Q4
            previous_quarter_month = 7  # Previous quarter is Q3

        # Return the previous quarter's start date
        return year, previous_quarter_month
    else:
        return None, None


def generate_custom_date_range(
    start_year: str|int, start_month: str|int, end_year: str|int, end_month: str|int
) -> tuple[Optional[str], Optional[str]]:
    start_month_number = month_to_number(start_month) if isinstance(start_month, str) else int(start_month)
    end_month_number = month_to_number(end_month) if isinstance(end_month, str) else int(end_month)
    try:
        start_date = datetime.datetime(int(start_year), start_month_number, 1)
        end_date = (
            datetime.datetime(int(end_year), end_month_number, 1)
            + relativedelta(months=1)
            - datetime.timedelta(days=1)
        )

        return start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None, None


def build_all_filter_clauses(
    filters: Dict[str, List[str]],
) -> Tuple[List[str], Dict[str, Any]]:
    """
    Build filter clauses for all columns in the filters. Handles single and multiple values.

    Example:
        Input:
            filters = {
                "status": ["active"],
                "type": ["A", "B"]
            }
        Output:
            (
                [
                    '"status" = :status',
                    '"type" IN (:type_0, :type_1)'
                ],
                {
                    "status": "active",
                    "type_0": "A",
                    "type_1": "B"
                }
            )
    """
    filter_clauses = []
    params = {}

    for filter_column, values in filters.items():
        if values:  # Only add filter if values exist
            if len(values) == 1:
                # Handle single value case
                param_name = filter_column
                params[param_name.lower()] = values[0]
                filter_clauses.append(
                    f"{filter_column.lower()} = :{param_name.lower()}"
                )
            else:
                # Handle multiple values case (existing logic)
                placeholders = []
                for i, value in enumerate(values):
                    param_name = f"{filter_column}_{i}".lower()
                    placeholders.append(f":{param_name.lower()}")
                    params[param_name.lower()] = value
                filter_clauses.append(
                    f"{filter_column.lower()} IN ({', '.join(placeholders)})"
                )

    return filter_clauses, params