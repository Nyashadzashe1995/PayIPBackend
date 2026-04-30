from typing import Dict, List, Optional
from pydantic import BaseModel

from DateClient import DateClient


class BillingBenchmarkRequest(BaseModel):
    filters: Dict[str, List[str]]
    date_range: Optional[DateClient] = None
    payip_customer_name: Optional[str] = None
