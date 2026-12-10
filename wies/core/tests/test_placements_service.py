import datetime as dt

import pytest
from django.test import TestCase

from wies.core.services.placements import parse_date_dmy


class ParseDateDmyTest(TestCase):
    """Tests for parse_date_dmy helper function"""

    def test_valid_date(self):
        """Test parsing a valid DD-MM-YYYY date"""
        result = parse_date_dmy("15-03-2025")
        assert result == dt.date(2025, 3, 15)

    def test_single_digit_day_month(self):
        """Test parsing date with single digit day and month"""
        result = parse_date_dmy("1-2-2025")
        assert result == dt.date(2025, 2, 1)

    def test_invalid_format_raises_error(self):
        """Test that invalid format raises ValueError"""
        with pytest.raises(ValueError, match=r"not enough values to unpack"):
            parse_date_dmy("15-03")  # Missing year

    def test_invalid_date_raises_error(self):
        """Test that invalid date raises ValueError"""
        with pytest.raises(ValueError, match=r"day is out of range|must be in range"):
            parse_date_dmy("31-02-2025")  # February 31st doesn't exist
