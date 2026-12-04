#!/usr/bin/env python3
"""
Print the observation's calendar date from its MWA metafits file.
This script is written by AI.
"""

import argparse
from datetime import timezone
from zoneinfo import ZoneInfo

from astropy.io import fits
from astropy.time import Time


def main():
    parser = argparse.ArgumentParser(
        description="Print the observation date from a metafits file as YYYY_MM_DD."
    )
    parser.add_argument("metafits", help="MWA metafits file")
    parser.add_argument(
        "--timezone",
        choices=("UTC", "WA"),
        default="UTC",
        help="calendar date in UTC or Western Australian time (default: UTC)",
    )
    args = parser.parse_args()

    date_obs = fits.getheader(args.metafits)["DATE-OBS"]
    obs_time = Time(date_obs, format="isot", scale="utc")
    tz = ZoneInfo("Australia/Perth") if args.timezone == "WA" else timezone.utc
    print(obs_time.to_datetime(timezone=tz).strftime("%Y_%m_%d"))


if __name__ == "__main__":
    main()
