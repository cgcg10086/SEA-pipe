#!/bin/python3
# this script examines an observation's referenced phase solution tile-by-tile, polarization-by-polarization.
# hyperdrive has averaged over time intervals, so the referenced solution is a single time interval.
# it fits a line to the solution of each tile and polarization, and report the standard deviation of the residuals.
# result will be stored as MySQL table, with columns: obsnum, tile, pol, slope, intercept, std_residuals, n_points_valid, flagged status (True/False)

import csv
import numpy as np
from pathlib import Path
from calplots.aocal import fromfile
import argparse
import sqlite3
import matplotlib.pyplot as plt


def usage():
    print("Usage: python phase_residuals.py <obsnum> <project_dir>")
    print("Example: python phase_residuals.py 1234567890 /path/to/project_dir")


def parse_args():
    """
    Parse command line arguments to get the obsnum and project directory.
    """
    parser = argparse.ArgumentParser(description="Examine referenced phase solution for an observation.")
    parser.add_argument("obsnum", type=int, help="Observation number")
    parser.add_argument("project_dir", type=str, help="Project directory containing the observation data")
    args = parser.parse_args()
    return args.obsnum, args.project_dir


def read_ref_solution(obsnum, project_dir):
    """
    The <obsnum>_local_gleam_model_solutions_initial_ref.bin file contains complex gain solutions for each tile and polarization.
    The referenced solution is devided by the reference tile solution to normalize the values.
    """
    solution_file = (Path(project_dir) / str(obsnum) / f"{obsnum}_local_gleam_model_solutions_initial_ref.bin")
    sol_ref = fromfile(solution_file)  # complex gain solutions for each tile and polarization, shape: (time interval, tile index, frequency channel, polarization)
    phase_sol_ref = np.angle(sol_ref)  # get the phase solution in radians
    print(f"Reference phase solution shape: {phase_sol_ref.shape}, (time interval, tile index, frequency channel, polarization)")
    print("Number of solution intervals:", phase_sol_ref.shape[0]) 
    return phase_sol_ref

def fit_line(x, y):
    slope, intercept = np.polyfit(x, y, 1)
    return slope, intercept

def compute_residuals(x, y, slope, intercept):
    y_fit = slope * x + intercept
    residuals = y - y_fit
    stddev_residuals = np.std(residuals)
    return stddev_residuals 

def plot_fit(x, y, slope, intercept, obsnum, tile, pol):
    """
    plot fit result in each sub=plot, one per tile, 2 polarizations in the same sub-plot.
    """
    y_fit = slope * x + intercept
    plt.figure(figsize=(10, 6))
    plt.plot(x, y, 'o', label='Data')
    plt.plot(x, y_fit, 'r-', label='Fit: y = {:.2f}x + {:.2f}'.format(slope, intercept))
    plt.title(f'Obsnum: {obsnum}, Tile: {tile}, Pol: {pol}')
    plt.xlabel('Index')
    plt.ylabel('Phase (degrees)')
    plt.legend()
    plt.grid()
    plt.savefig(f'fit_obs{obsnum}_tile{tile}_pol{pol}.png')
    plt.close() 


def add_to_csv(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged):  
    with open('phase_residuals.csv', mode='a', newline='') as file:
        writer = csv.writer(file)
        writer.writerow([obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged])
    return 0


def add_to_sql_table(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged):  
    """
    I need to check this function...
    """
    conn = sqlite3.connect('phase_residuals.db')
    cursor = conn.cursor()
    cursor.execute('''CREATE TABLE IF NOT EXISTS phase_residuals (
                        obsnum INTEGER,
                        tile INTEGER,
                        pol INTEGER,
                        slope REAL,
                        intercept REAL,
                        std_residuals REAL,
                        n_points INTEGER,
                        flagged BOOLEAN
                    )''')
    cursor.execute("INSERT INTO phase_residuals VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged))
    conn.commit()
    conn.close()

    return 0

if __name__ == "__main__":
    obsnum,  project_dir = parse_args() # parse the command line arguments to get the obsnum
    
    if not args.csv_dir or not args.csv_files:
        usage()

    phase_sol_ref = read_ref_solution(obsnum, project_dir) # read the reference solution from the bin file 

    # hyperdrive should have averaged over the 74 time intervals, so the referenced solution is a single time interval, not 74.
    n_intervals = phase_sol_ref.shape[0]
    if n_intervals != 1:
        raise ValueError(f"Expected one solution time interval, but found {n_intervals}.")
    
    # phase_sol_ref should be: (time interval, tile index, frequency channel, polarization) 
    for tile in range(phase_sol_ref.shape[1]):  # loop over tiles

        for pol in (0, 3):  # loop over XX, YY only, skip XY, YX
            y = phase_sol_ref[0, tile, :, pol]  # all channels in the single solution interval
            print(f"Tile {tile}, polarization {pol} (radians): {y}")

            x = np.arange(len(y))
            valid = np.isfinite(y)
            x, y = x[valid], y[valid]
            n_points = len(x)

            if n_points < 2:
                print(f"Tile {tile}, polarization {pol} has fewer than two valid channels; cannot fit.")
                slope, intercept, std_residuals = None, None, None
                flagged = True
            
            else:
                y = np.rad2deg(np.unwrap(y))
                slope, intercept = fit_line(x, y) # fit a line to the solution
                std_residuals = compute_residuals(x, y, slope, intercept) # compute the standard deviation of the residuals
                flagged = False 
            

            add_to_csv(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged)
            add_to_sql_table(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged)

            
