from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from pydantic import BaseModel, model_validator
from sqlalchemy import Table
from DateClient import DateClient
import structlog

log = structlog.get_logger(__name__)


class TableGenerator(BaseModel):
    selected_columns: List[str]
    aggregations: Optional[Dict[str, str | List[str]]] = None
    filters: Optional[Dict[str, str | int]] = None
    sorting: Optional[List[Dict[str, Any]]] = None
    DateRange: Optional[DateClient] = None
    auto_include_long_description: bool = True  # Flag to auto-add "long_description"

    @model_validator(mode="after")
    def set_dates(self):
        """
        If all date components are present, create start_date and end_date.
        """
        if self.filters:
            start_year = self.filters.get("start_year")
            start_month = self.filters.get("start_month")
            start_day = self.filters.get("start_day")
            end_year = self.filters.get("end_year")
            end_month = self.filters.get("end_month")
            end_day = self.filters.get("end_day")

            if all([start_year, start_month, start_day, end_year, end_month, end_day]):
                try:
                    self.DateRange = DateClient(
                        start_year=str(start_year),
                        start_month=str(start_month),
                        start_day=str(start_day),
                        end_year=str(end_year),
                        end_month=str(end_month),
                        end_day=str(end_day),
                    )
                except Exception as e:
                    log.error("Date parameter validation failed",
                              error=str(e),
                              date_params={
                                  "start": f"{start_year}-{start_month}-{start_day}",
                                  "end": f"{end_year}-{end_month}-{end_day}"
                              },
                              exc_info=True)
                    raise HTTPException(
                        status_code=400, detail="Invalid date parameters provided."
                    )
        return self

    def get_columns_sql(self) -> str:
        """
        Returns the raw columns portion for the SELECT clause.
        This is based on the selected_columns list (as provided by the front end).
        If auto_include_long_description is enabled, then long_description is added
        if not already present.
        """
        cols = list(self.selected_columns)
        if self.auto_include_long_description and not any(
            col.lower() == "long_description" for col in cols
        ):
            cols.append("long_description")
        return ", ".join(cols)

    def get_aggregations_sql(self) -> str:
        """
        Returns the aggregated expressions for the SELECT clause.
        For every entry in aggregations with a function (SUM, COUNT, AVG, MAX, MIN),
        an expression is created (for example, COUNT(billing_line) AS COUNT_billing_line).
        Supports both single aggregation functions (str) and multiple aggregation
        functions (List[str]) per column.
        """
        if not self.aggregations:
            return ""

        agg_fragments = []
        for col, agg in self.aggregations.items():
            # Handle both single aggregation (str) and multiple aggregations (List[str])
            if isinstance(agg, str):
                agg_list = [agg]
            else:
                agg_list = agg

            # Process each aggregation function for this column
            for agg_func in agg_list:
                if agg_func.upper() in ["SUM", "COUNT", "AVG", "MAX", "MIN"]:
                    agg_fragments.append(f"{agg_func.upper()}({col}) AS {agg_func.upper()}_{col}")

        # Prepend a comma if there are raw columns
        prefix = ", " if self.get_columns_sql() else ""
        return prefix + ", ".join(agg_fragments) if agg_fragments else ""

    def get_group_by_sql(self) -> str:
        """
        Returns the GROUP BY clause.
        When any aggregations are present, the raw (non-aggregated) columns must appear in GROUP BY.
        Here we simply use all the columns in selected_columns (plus auto-included long_description if enabled).
        """
        if self.aggregations:
            cols = list(self.selected_columns)
            if self.auto_include_long_description and not any(
                col.lower() == "long_description" for col in cols
            ):
                cols.append("long_description")
            return "GROUP BY " + ", ".join(col.upper() for col in cols)
        return ""

    def validate_sql(self, table: Table) -> None:
        """
        Validates that the selected columns and the aggregation columns exist on the given table.
        `table.columns` is assumed to be a dictionary with keys as the available column names.
        """
        table_columns = set(key.upper() for key in table.columns.keys())

        # Validate raw selected columns.
        invalid_selected_columns = [
            col for col in self.selected_columns if col.upper() not in table_columns
        ]
        if invalid_selected_columns:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid selected columns: {', '.join(invalid_selected_columns)}",
            )

        # Validate aggregation columns and functions.
        if self.aggregations:
            invalid_aggregation_columns = [
                col
                for col in self.aggregations.keys()
                if col.upper() not in table_columns
            ]

            invalid_aggregation = []
            for col, agg in self.aggregations.items():
                # Handle both single aggregation (str) and multiple aggregations (List[str])
                if isinstance(agg, str):
                    agg_list = [agg]
                else:
                    agg_list = agg

                # Check each aggregation function
                for agg_func in agg_list:
                    if agg_func.upper() not in ["SUM", "COUNT", "AVG", "MAX", "MIN", "NONE"]:
                        invalid_aggregation.append(agg_func)

            if invalid_aggregation_columns or invalid_aggregation:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Invalid aggregation columns: {', '.join(invalid_aggregation_columns)} "
                        f"Invalid aggregation functions: {', '.join(invalid_aggregation)}"
                    ),
                )

    def get_output_columns(self) -> List[str]:
        """
        Returns a list of expected output columns.
        This is a concatenation of the raw columns and a lowercased alias for each aggregated column.
        For example, if selected_columns contains "billing_line" and aggregations contains
        {"billing_line": "Count"}, then the output columns will include both "billing_line" and "count_billing_line".
        Supports multiple aggregations per column.
        """
        raw_cols = list(self.selected_columns)
        if self.auto_include_long_description and not any(
            col.lower() == "long_description" for col in raw_cols
        ):
            raw_cols.append("long_description")

        agg_cols = []
        for col, agg in (self.aggregations or {}).items():
            # Handle both single aggregation (str) and multiple aggregations (List[str])
            if isinstance(agg, str):
                agg_list = [agg]
            else:
                agg_list = agg

            # Process each aggregation function for this column
            for agg_func in agg_list:
                if agg_func.upper() in ["SUM", "COUNT", "AVG", "MAX", "MIN"]:
                    agg_cols.append(f"{agg_func.upper()}_{col}".lower())

        return raw_cols + agg_cols
