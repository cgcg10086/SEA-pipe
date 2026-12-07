#!/bin/python3
# this is a toy script to test the connection to Nectar. 
# the final script will be: 
import pandas as pd
import sqlite3
import argparse
import os
from sqlalchemy import (create_engine, MetaData, Table, Column, BigInteger, Date, DateTime, Enum, func)

# csv_dir="/scratch/pawsey0272/gcchen/test10_semi_auto/summary_obs_list/" # for one test with only 2 obsnum
# csv_files=["table.csv"] 


def get_args():
    """
    arguments: 
        csv_directory
        csv_files
    """
    parser = argparse.ArgumentParser(description="Test the connection to Nectar")
    parser.add_argument("--csv_dir", type=str, default=csv_dir, help="Directory containing CSV files")
    parser.add_argument("--csv_files", nargs='+', help="List of CSV files to process")
    return parser.parse_args()

def usage():
    print("Usage: python db_sqlite.py --csv_dir <csv_directory> --csv_files <csv_file1> <csv_file2> ...")
    print("Example: python db_sqlite.py --csv_dir /path/to/csvs --csv_files file1.csv file2.csv")

def csv_to_sqlite(csv_dir, csv_files):
    """
    Convert CSV files to SQLite database
    """
    conn = sqlite3.connect('obs_list.db')
    for csv_file in csv_files:
        df = pd.read_csv(f"{csv_dir}/{csv_file}")
        table_name = csv_file.split('.')[0]  # Use the filename (without extension) as the table name
        df.to_sql(table_name, conn, if_exists='replace', index=False)  # warning: this method does not define data types.
        print(f"Inserted {len(df)} records into table '{table_name}'")
    conn.close()



if __name__ == "__main__":
    
    args = get_args()

    if not args.csv_dir or not args.csv_files:
        usage()
    else:
        csv_to_sqlite(args.csv_dir, args.csv_files)  
