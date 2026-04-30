from pydantic import BaseModel
from typing import List


class ColumnRequest(BaseModel):
    customer_name: str
    year: str
    month: str
    columns: List[str]


class BinMapColumnRequest(ColumnRequest):
    bin_map: str


class BillingLineColumnRequest(ColumnRequest):
    billing_line: str
