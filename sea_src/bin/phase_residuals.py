#!/bin/python3
# this script examines an observation's referenced phase solution tile-by-tile, polarization-by-polarization.
# it's mostly by human, with plotting functions and read_tile_names() written by AI and some in-line suggestion here and there under human oversight.
# hyperdrive has averaged over time intervals, so the referenced solution is a single time interval.
# it fits a line to the solution of each tile and polarization, and report the standard deviation of the residuals.
# Results are stored in CSV and SQLite; SQLite omits the fit slope and intercept.

import csv
import numpy as np
from pathlib import Path
from astropy.io import fits
from calplots.aocal import fromfile
import argparse
import sqlite3
import matplotlib
matplotlib.use('Agg')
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


def read_tile_names(obsnum, project_dir, n_tiles):
    """
    this function reads the tile names from the metafits file and returns a list of tile names in order of their indices.
    """
    metafits_file = Path(project_dir) / str(obsnum) / f"{obsnum}.metafits"
    names = {}
    with fits.open(metafits_file) as hdus:
        for row in hdus["TILEDATA"].data:
            antenna = int(row["Antenna"])
            name = row["TileName"].strip()
            if isinstance(name, bytes):
                name = name.decode("ascii")
            if antenna in names and names[antenna] != name:
                raise ValueError(f"Inconsistent tile names for antenna {antenna} in {metafits_file}.")
            names[antenna] = name
    if set(names) != set(range(n_tiles)):
        raise ValueError(f"Tile indices in {metafits_file} do not match the {n_tiles} solution tiles.")
    return [names[tile] for tile in range(n_tiles)]

def fit_line(x, y):
    slope, intercept = np.polyfit(x, y, 1)
    return slope, intercept

def compute_residuals(x, y, slope, intercept):
    y_fit = slope * x + intercept
    residuals = y - y_fit
    stddev_residuals = np.std(residuals)
    return stddev_residuals 

def plot_fit(ax, x, y, slope, intercept, std_residuals, pol):
    """
    This plotting function is moastly written by AI.
    Plot solution (and fit results) for each tile using the same layout as autocal for easy comparison.
    """
    if pol == 'xx':
        color = 'cyan'  
        fit_color = 'blue'
    else:
        color = 'magenta'
        fit_color = 'red'
    
    if std_residuals is None:
        label = f"{pol.upper()}: insufficient data"
    else:
        ax.plot(x, y, '.', color=color, markersize=0.5, alpha=0.3)
        ax.plot(x, slope * x + intercept, '-', color=fit_color, linewidth=1.0)
        label = f"{pol.upper()} std: {std_residuals:.1f} deg"
    ax.text(0.02, 0.97 if pol == 'xx' else 0.79, label,
            transform=ax.transAxes, color=fit_color, fontsize=4.5, va='top', ha='left')


def add_to_csv(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged):  
    with open('phase_residuals.csv', mode='a', newline='') as file:
        writer = csv.writer(file)
        writer.writerow([obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged])
    return 0


def initialize_sql_table():
    with sqlite3.connect('phase_residuals.db') as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS phase_residuals (
                        obsnum INTEGER,
                        tile INTEGER,
                        pol TEXT,
                        std_residuals REAL,
                        n_points INTEGER,
                        flagged BOOLEAN
                    )''')
        columns = [row[1] for row in conn.execute("PRAGMA table_info(phase_residuals)")]
        expected = ['obsnum', 'tile', 'pol', 'std_residuals', 'n_points', 'flagged']
        if columns != expected:
            raise ValueError(
                "The existing phase_residuals.db has an incompatible phase_residuals table. "
                "Use a new database or migrate the existing table manually; no data was removed."
            )


def add_to_sql_table(obsnum, tile, pol, std_residuals, n_points, flagged):
    with sqlite3.connect('phase_residuals.db') as conn:
        conn.execute(
            "INSERT INTO phase_residuals (obsnum, tile, pol, std_residuals, n_points, flagged) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (obsnum, tile, pol, std_residuals, n_points, flagged),
        )

if __name__ == "__main__":
    obsnum,  project_dir = parse_args() # parse the command line arguments to get the obsnum

    phase_sol_ref = read_ref_solution(obsnum, project_dir) # read the reference solution from the bin file 

    # hyperdrive should have averaged over the 74 time intervals, so the referenced solution is a single time interval, not 74.
    n_intervals = phase_sol_ref.shape[0]
    if n_intervals != 1:
        raise ValueError(f"Expected one solution time interval, but found {n_intervals}.")

    n_tiles = phase_sol_ref.shape[1]
    if n_tiles == 0:
        raise ValueError("The solution file contains no tiles.")
    
    try:
        tile_names = read_tile_names(obsnum, project_dir, n_tiles)
    except Exception as error:      # the names are only labels for the plot: do not lose the results because of them
        print(f"WARNING: could not read the tile names ({error}); the plot will show tile numbers only.")
        tile_names = [f"tile {tile}" for tile in range(n_tiles)]
    
    # tile_names = read_tile_names(obsnum, project_dir, n_tiles)
    initialize_sql_table()
    if n_tiles <= 128:
        nrows = 8
    elif n_tiles <= 256:
        nrows = 10
    else:
        nrows = 16
    ncols = (n_tiles + nrows - 1) // nrows
    fig, axes = plt.subplots(nrows, ncols, figsize=(16, 9), squeeze=False)
    for ax in axes.flat[n_tiles:]:
        ax.set_visible(False)
    
    # phase_sol_ref should be: (time interval, tile index, frequency channel, polarization) 
    for tile in range(phase_sol_ref.shape[1]):  # loop over tiles
        ax = axes.flat[tile]
        ax.set_title(f"{tile}: {tile_names[tile]}", fontsize=5.5, pad=2)
        ax.set_xlim(-0.5, phase_sol_ref.shape[2] - 0.5)
        ax.tick_params(labelsize=4, length=1, pad=1)
        if tile % ncols != 0:
            ax.tick_params(labelleft=False)
        ax.grid(True, alpha=0.3)

        for pol, pol_index in (('xx', 0), ('yy', 3)):  
            y = phase_sol_ref[0, tile, :, pol_index]  # all channels in the single solution interval
            # print(f"Tile {tile}, polarization {pol} (radians): {y}")

            x = np.arange(len(y))
            valid = np.isfinite(y)
            x, y = x[valid], y[valid]
            n_points = len(x)

            if n_points < 3:
                print(f"Tile {tile}, polarization {pol} has fewer than three valid channels; cannot fit.")
                slope, intercept, std_residuals = None, None, None
                flagged = True
            
            else:
                y = np.rad2deg(np.unwrap(y))
                slope, intercept = fit_line(x, y) # fit a line to the solution
                std_residuals = compute_residuals(x, y, slope, intercept) # compute the standard deviation of the residuals
                flagged = False 
            
            plot_fit(ax, x, y, slope, intercept, std_residuals, pol)

            add_to_csv(obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged)
            add_to_sql_table(obsnum, tile, pol, std_residuals, n_points, flagged)

    fig.suptitle(f"Phase fits for obsid {obsnum}", fontsize=13)
    fig.supxlabel("Channel index", fontsize=8)
    fig.supylabel("Unwrapped phase (degrees)", fontsize=8)
    fig.subplots_adjust(left=0.035, right=0.995, bottom=0.04, top=0.94,
                        wspace=0.08, hspace=0.42)
    plot_file = f"phase_fits_{obsnum}.png"
    fig.savefig(plot_file, dpi=400)
    plt.close(fig)
    print(f"Saved phase fits to {plot_file}")
