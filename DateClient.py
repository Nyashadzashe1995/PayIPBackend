from typing import Dict, Optional
from pydantic import BaseModel, model_validator
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta


class DateClient(BaseModel):
    start_year: str
    start_month: str | int
    start_day: str
    end_year: str
    end_month: str | int
    end_day: str
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    start_date_quarter: Optional[datetime] = None
    end_date_quarter: Optional[datetime] = None

    @model_validator(mode="after")
    def set_dates(self):
        """
        Validates and initializes date attributes after model creation.
        Converts month strings to numbers and creates datetime objects.
        """
        # Convert month strings to numbers if needed
        self.start_month = self._convert_month(self.start_month)
        self.end_month = self._convert_month(self.end_month)

        self.start_date = self.create_start_datetime()
        self.end_date = self.create_end_datetime()
        return self

    def create_start_datetime(self) -> datetime:
        """
        Creates a datetime object from the start date components.

        Returns:
            datetime: A datetime object representing the start date.
        """
        return datetime.strptime(
            f"{self.start_year}-{self.start_month}-{self.start_day}", "%Y-%m-%d"
        )

    def create_end_datetime(self) -> datetime:
        """
        Creates a datetime object from the end date components.

        Returns:
            datetime: A datetime object representing the end date.
        """
        return datetime.strptime(
            f"{self.end_year}-{self.end_month}-{self.end_day}", "%Y-%m-%d"
        )

    def _sync_date_components(self) -> None:
        """
        Synchronizes the year, month, and day string fields with the current start_date and end_date.
        """
        if self.start_date:
            self.start_year = str(self.start_date.year)
            self.start_month = str(self.start_date.month).zfill(2)
            self.start_day = str(self.start_date.day).zfill(2)
        if self.end_date:
            self.end_year = str(self.end_date.year)
            self.end_month = str(self.end_date.month).zfill(2)
            self.end_day = str(self.end_date.day).zfill(2)

    def set_full_calendar_year_from_start_date(self) -> None:
        """
        Sets the date range to the full calendar year based on the start date's year.
        Updates start_date to January 1st and end_date to December 31st of that year.
        """
        self.start_date = datetime(self.start_date.year, 1, 1)
        self.end_date = datetime(self.start_date.year, 12, 31)
        self._sync_date_components()

    def extend_to_364_days_forward(self) -> None:
        """
        Extends the date range to cover exactly 364 days forward from the start date.
        Updates the end_date to be 364 days after the start_date.
        """
        self.end_date = self.start_date + relativedelta(months=12) - timedelta(days=1)
        self._sync_date_components()

    def extend_to_364_days_backward(self) -> None:
        """
        Extends the date range to cover exactly 12 months backward from the end date.
        Updates the start_date to be 12 months before the end_date.
        """
        self.start_date = self.end_date - relativedelta(months=12) + timedelta(days=1)
        self._sync_date_components()

    def calculate_start_of_quarter(self) -> None:
        """
        Determines the first day of the quarter containing the start_date.
        Creates a start_date_quarter attribute with this value.
        """
        start_date = self.start_date
        month = start_date.month
        if month in [1, 2, 3]:
            self.start_date_quarter = datetime(start_date.year, 1, 1)
        elif month in [4, 5, 6]:
            self.start_date_quarter = datetime(start_date.year, 4, 1)
        elif month in [7, 8, 9]:
            self.start_date_quarter = datetime(start_date.year, 7, 1)
        else:
            self.start_date_quarter = datetime(start_date.year, 10, 1)

    def calculate_end_of_quarter(self) -> None:
        """
        Determines the last day of the quarter containing the end_date.
        Creates an end_date_quarter attribute with this value.
        """
        end_date = self.end_date
        month = end_date.month
        if month in [1, 2, 3]:
            self.end_date_quarter = datetime(end_date.year, 3, 31)
        elif month in [4, 5, 6]:
            self.end_date_quarter = datetime(end_date.year, 6, 30)
        elif month in [7, 8, 9]:
            self.end_date_quarter = datetime(end_date.year, 9, 30)
        else:
            self.end_date_quarter = datetime(end_date.year, 12, 31)

    def get_date_range_param(self) -> Dict[str, str]:
        """
        Returns a dictionary containing the start and end dates formatted as strings.

        Returns:
            Dict[str, str]: A dictionary with 'start_date' and 'end_date' keys and
                           ISO formatted date strings as values.
        """
        return {
            "start_date": self.start_date.strftime("%Y-%m-%d"),
            "end_date": self.end_date.strftime("%Y-%m-%d"),
        }

    def validate_12_month_range(self) -> None:
        """
        Validates that the date range spans at least 12 months.
        If not, adjusts the start_date to make a 12-month period ending on end_date.
        """
        if (self.end_date - self.start_date).days < 365:
            self.start_date = (
                self.end_date - relativedelta(months=12) + timedelta(days=1)
            )
            self._sync_date_components()

    def get_quarter_start_month(self, month: int) -> int:
        """
        Returns the first month of the quarter containing the given month.

        Args:
            month (int): The month number (1-12).

        Returns:
            int: The first month number of the quarter (1, 4, 7, or 10).

        Raises:
            ValueError: If the month is not in the range 1-12.
        """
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

    def set_to_quarter_period_from_start_date(self) -> None:
        """
        Adjusts the start and end dates to represent the full quarter containing the start date.
        Updates start_date to the first day of the quarter and end_date to the last day.
        """
        quarter_start = self.get_quarter_start_month(self.start_date.month)
        start_date = datetime(self.start_date.year, quarter_start, 1)

        if quarter_start == 1:
            end_date = datetime(self.start_date.year, 3, 31)
        elif quarter_start == 4:
            end_date = datetime(self.start_date.year, 6, 30)
        elif quarter_start == 7:
            end_date = datetime(self.start_date.year, 9, 30)
        else:  # quarter_start == 10
            end_date = datetime(self.start_date.year, 12, 31)

        self.start_date = start_date
        self.end_date = end_date
        self._sync_date_components()

    def set_to_quarter_period_from_end_date(self) -> None:
        """
        Adjusts the start and end dates to represent the full quarter containing the end date.
        Updates start_date to the first day of the quarter and end_date to the last day.
        """
        quarter_start = self.get_quarter_start_month(self.end_date.month)
        start_date = datetime(self.end_date.year, quarter_start, 1)

        if quarter_start == 1:
            end_date = datetime(self.end_date.year, 3, 31)
        elif quarter_start == 4:
            end_date = datetime(self.end_date.year, 6, 30)
        elif quarter_start == 7:
            end_date = datetime(self.end_date.year, 9, 30)
        else:  # quarter_start == 10
            end_date = datetime(self.end_date.year, 12, 31)

        self.start_date = start_date
        self.end_date = end_date
        self._sync_date_components()

    def set_to_previous_quarter(self) -> None:
        """
        Adjusts the dates to represent the quarter before the current quarter.
        Updates both start_date and end_date to the previous quarter's period.
        """
        current_quarter_month = self.get_quarter_start_month(self.start_date.month)

        if current_quarter_month == 1:  # Q1
            previous_quarter_month = 10  # Previous quarter is Q4
            previous_quarter_year = self.start_date.year - 1
        elif current_quarter_month == 4:  # Q2
            previous_quarter_month = 1  # Previous quarter is Q1
            previous_quarter_year = self.start_date.year
        elif current_quarter_month == 7:  # Q3
            previous_quarter_month = 4  # Previous quarter is Q2
            previous_quarter_year = self.start_date.year
        else:  # Q4
            previous_quarter_month = 7  # Previous quarter is Q3
            previous_quarter_year = self.start_date.year

        self.start_date = datetime(previous_quarter_year, previous_quarter_month, 1)
        if previous_quarter_month == 1:
            self.end_date = datetime(previous_quarter_year, 3, 31)
        elif previous_quarter_month == 4:
            self.end_date = datetime(previous_quarter_year, 6, 30)
        elif previous_quarter_month == 7:
            self.end_date = datetime(previous_quarter_year, 9, 30)
        else:  # previous_quarter_month == 10
            self.end_date = datetime(previous_quarter_year, 12, 31)
        self._sync_date_components()

    def set_to_month_period(self) -> None:
        """
        Adjusts the start and end dates to represent the full month of start_date.
        Sets start_date to the first day of the month and end_date to the last day.
        """
        self.start_date = datetime(self.start_date.year, self.start_date.month, 1)
        next_month = self.start_date + relativedelta(months=1)
        self.end_date = next_month - timedelta(days=1)
        self._sync_date_components()

    def set_to_previous_month(self) -> None:
        """
        Adjusts the dates to represent the month before the current month.
        Updates both start_date and end_date to the previous month's period.
        """
        current_month = self.start_date
        previous_month = current_month - relativedelta(months=1)
        self.start_date = datetime(previous_month.year, previous_month.month, 1)
        self.end_date = datetime(
            current_month.year, current_month.month, 1
        ) - timedelta(days=1)
        self._sync_date_components()

    def calculate_months_offset(self) -> int:
        """
        Calculates the number of months between start_date and end_date inclusively.

        Returns:
            int: The number of months in the date range (including both start and end months).
                 Returns 0 if either date is None.
        """
        if not self.start_date or not self.end_date:
            return 0

        years_diff = self.end_date.year - self.start_date.year
        months_diff = self.end_date.month - self.start_date.month

        # Add 1 to include both start and end months in the count
        total_months = years_diff * 12 + months_diff + 1

        return total_months

    @staticmethod
    def _convert_month(month_input: str | int) -> str:
        """
        Converts a month name, abbreviation, or number to its two-digit numeric representation.

        Args:
            month_input: The month as an integer (1-12), a string number ('1', '01'),
                         a month name ('January'), or an abbreviation ('Jan').

        Returns:
            str: The two-digit month number as a string (e.g., '01' for January).

        Raises:
            ValueError: If the month input is invalid, out of range, or an empty/whitespace string.
            TypeError: If the month input is not a string or an integer.
        """
        if isinstance(month_input, int):
            if 1 <= month_input <= 12:
                return str(month_input).zfill(2)
            else:
                raise ValueError("Numeric month (integer) must be in the range 1 to 12.")

        if not isinstance(month_input, str):
            raise TypeError(f"Month input must be a string or integer, received type {type(month_input).__name__}.")

        # At this point, month_input is a string.
        month_str_stripped = month_input.strip()

        if not month_str_stripped:
            # Matches the original error message wording
            raise ValueError("Month abbreviation cannot be empty.")

        # Check if the stripped string is a number
        if month_str_stripped.isdigit():
            month_num = int(month_str_stripped)
            if 1 <= month_num <= 12:
                return str(month_num).zfill(2)
            else:
                raise ValueError("Numeric month string must be in the range 01 to 12.")

        # If not purely numeric, try parsing as name/abbreviation
        month_dict = {
            "jan": 1, "january": 1,
            "feb": 2, "february": 2,
            "mar": 3, "march": 3,
            "apr": 4, "april": 4,
            "may": 5, # Corrected from potential duplicate
            "jun": 6, "june": 6,
            "jul": 7, "july": 7,
            "aug": 8, "august": 8,
            "sep": 9, "september": 9,
            "oct": 10, "october": 10,
            "nov": 11, "november": 11,
            "dec": 12, "december": 12,
        }
        # Add full month name "may" if it was missing, ensure "may" maps to 5
        month_dict["may"] = 5 # Ensures 'may' (lowercase full name) is covered

        month_lower = month_str_stripped.lower()
        if month_lower in month_dict:
            return str(month_dict[month_lower]).zfill(2)
        else:
            raise ValueError(f"Invalid month abbreviation or name: '{month_input}'.")
