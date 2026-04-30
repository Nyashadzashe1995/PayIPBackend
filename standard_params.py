# standard_params.py
from typing import Any, Dict, Optional
from fastapi import Request, Depends
from pydantic import BaseModel
from DateClient import DateClient
import structlog

log = structlog.get_logger(__name__)


class ExplicitQueryParams(BaseModel):
    customer_name: Optional[str] = None
    start_year: Optional[str] = None
    start_month: Optional[str] = None
    start_day: Optional[str] = None
    end_year: Optional[str] = None
    end_month: Optional[str] = None
    end_day: Optional[str] = None


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    s = str(val).strip().lower()
    return s in ("true", "1", "yes", "on")


class StandardParams(BaseModel):
    customer_name: Optional[str] = None
    start_year: Optional[str] = None
    start_month: Optional[str] = None
    start_day: Optional[str] = None
    end_year: Optional[str] = None
    end_month: Optional[str] = None
    end_day: Optional[str] = None
    date_properties: Optional[DateClient] = None
    has_retried: bool = False
    additional_params: Optional[Dict[str, Any]] = None

    # client-type flags (optional in request; we’ll default to False)
    is_issuer: Optional[bool] = None
    is_acquirer: Optional[bool] = None
    is_both_issuer_and_acquirer: Optional[bool] = None
    is_customer_fees: Optional[bool] = None

    class Config:
        extra = "allow"
        populate_by_name = True

    def build_parameters(self) -> Dict[str, Any]:
        parameters: Dict[str, Any] = {}

        if self.customer_name:
            parameters["customer_name"] = self.customer_name

        if (
            self.date_properties
            and self.date_properties.start_date
            and self.date_properties.end_date
        ):
            parameters["start_date"] = self.date_properties.start_date.strftime("%Y-%m-%d")
            parameters["end_date"] = self.date_properties.end_date.strftime("%Y-%m-%d")
        elif all([self.start_year, self.start_month, self.end_year, self.end_month]):
            start_day_to_use = str(self.start_day) if self.start_day else "1"
            end_day_to_use = str(self.end_day) if self.end_day else "1"
            self.date_properties = DateClient(
                start_year=str(self.start_year),
                start_month=str(self.start_month),
                start_day=start_day_to_use,
                end_year=str(self.end_year),
                end_month=str(self.end_month),
                end_day=end_day_to_use,
            )
            parameters["start_date"] = self.date_properties.start_date.strftime("%Y-%m-%d")
            parameters["end_date"] = self.date_properties.end_date.strftime("%Y-%m-%d")
        else:
            parameters["start_date"] = None
            parameters["end_date"] = None

        if self.additional_params:
            parameters.update(self.additional_params)

        # strip Nones so SQLAlchemy doesn't bind NULLs for required fields
        return {k: v for k, v in parameters.items() if v is not None}

    def build_parameters_with_client_type(self) -> Dict[str, Any]:
        """
        Always bind client-type flags for SQL, defaulting to False when not provided.
        Also accepts flags that may arrive as strings in additional_params (e.g. '?is_issuer=true').
        """
        parameters = self.build_parameters()

        # Prefer explicit model fields if provided; otherwise fall back to additional_params
        ap = self.additional_params or {}

        is_issuer = self.is_issuer
        if is_issuer is None and "is_issuer" in ap:
            is_issuer = _to_bool(ap.get("is_issuer"))

        is_acquirer = self.is_acquirer
        if is_acquirer is None and "is_acquirer" in ap:
            is_acquirer = _to_bool(ap.get("is_acquirer"))

        is_both = self.is_both_issuer_and_acquirer
        if is_both is None and "is_both_issuer_and_acquirer" in ap:
            is_both = _to_bool(ap.get("is_both_issuer_and_acquirer"))

        is_customer = self.is_customer_fees
        if is_customer is None and "is_customer_fees" in ap:
            is_customer = _to_bool(ap.get("is_customer_fees"))

        # Default all missing flags to False so bind params always exist
        parameters["is_issuer"] = _to_bool(is_issuer)
        parameters["is_acquirer"] = _to_bool(is_acquirer)
        parameters["is_both_issuer_and_acquirer"] = _to_bool(is_both)
        parameters["is_customer_fees"] = _to_bool(is_customer)

        return parameters

    @staticmethod
    def build_benchmark_parameters(parameters: Dict[str, Any]) -> Dict[str, Any]:
        # only used for benchmarks in the test branch
        parameters["customer_name"] = "NEDBANK_LIMITED"
        return parameters


async def get_standard_params(
    request: Request, explicit_params: ExplicitQueryParams = Depends()
) -> StandardParams:
    # capture all query params (including unknown ones like is_issuer=true)
    query_params_from_request = dict(request.query_params)

    known_param_keys = set(ExplicitQueryParams.model_fields.keys())

    # anything not explicitly modeled ends up as additional_params
    actual_additional_params = {
        k: v for k, v in query_params_from_request.items() if k not in known_param_keys
    }

    date_properties = None
    if all(
        getattr(explicit_params, f) is not None
        for f in ["start_year", "start_month", "start_day", "end_year", "end_month", "end_day"]
    ):
        try:
            date_properties = DateClient(
                start_year=str(explicit_params.start_year),
                start_month=str(explicit_params.start_month),
                start_day=str(explicit_params.start_day),
                end_year=str(explicit_params.end_year),
                end_month=str(explicit_params.end_month),
                end_day=str(explicit_params.end_day),
            )
        except Exception as e:
            log.warning(
                "Failed to parse date parameters",
                error=str(e),
                params={
                    "start": f"{explicit_params.start_year}-{explicit_params.start_month}-{explicit_params.start_day}",
                    "end": f"{explicit_params.end_year}-{explicit_params.end_month}-{explicit_params.end_day}",
                },
            )
            date_properties = None

    standard_params_data = explicit_params.model_dump()
    standard_params_data["date_properties"] = date_properties
    standard_params_data["additional_params"] = actual_additional_params or None

    return StandardParams(**standard_params_data)
