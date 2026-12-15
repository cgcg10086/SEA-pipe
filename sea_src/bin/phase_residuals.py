#!/bin/python3
# usage: python phase_residuals.py <obsnum> <project_dir> [--earlier <filename>]
# this script examines an observation's referenced phase solution tile-by-tile, polarization-by-polarization.
# The main method is from https://github.com/angie-wasz/pipeline_software/blob/main/quality_scripts/calc_quality.py
# Partly by human, partly from calc_quality.py, partly by AI + in-line suggestion under human oversight.
# Plotting functions + read_tile_names() written by AI.
# hyperdrive has averaged over time intervals, so the referenced solution is a single time interval.
# it fits a line to the solution of each tile and polarization, and report the standard deviation of the residuals.
# Tile results are stored in phase_residuals_by_tile.csv and SQLite;
# the overall spread and pointing metadata are stored in phase_residuals_overall.csv.
# Outputs are written in a quality folder under <project_dir>/<obsnum>.

import csv
import numpy as np
from datetime import datetime
from pathlib import Path
import re
from astropy.io import fits
from calplots.aocal import fromfile
import argparse
import sqlite3
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def usage():
    print("Usage: python phase_residuals.py <obsnum> <project_dir>")
    print("Example: python phase_residuals.py 1447262000 /path/to/project_dir")
    print("Optional: python phase_residuals.py 1447262000 /path/to/project_dir --earlier earlier_20261202_151711_1447262000_local_gleam_model_solutions_initial_ref.bin")


def parse_args():
    """
    Parse command line arguments to get the obsnum and project directory.
    """
    parser = argparse.ArgumentParser(description="Examine referenced phase solution for an observation.")
    parser.add_argument("obsnum", type=int, help="Observation number")
    parser.add_argument("project_dir", type=str, help="Project directory containing the observation data")
    parser.add_argument("--earlier", help="Earlier referenced solution filename in the observation directory")
    args = parser.parse_args()
    return args.obsnum, args.project_dir, args.earlier


def read_ref_solution(solution_file):
    """
    The <obsnum>_local_gleam_model_solutions_initial_ref.bin file contains complex gain solutions for each tile and polarization.
    The referenced solution is devided by the reference tile solution to normalize the values.
    """
    sol_ref = fromfile(solution_file)  # complex gain solutions for each tile and polarization, shape: (time interval, tile index, frequency channel, polarization)
    print(f"Reference phase solution shape: {sol_ref.shape}, (time interval, tile index, frequency channel, polarization)")
    print("Number of solution intervals:", sol_ref.shape[0])
    
    return sol_ref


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


def read_pointing(obsnum, project_dir):
    """Read pointing coordinates and observation date from the metafits."""
    metafits_file = Path(project_dir) / str(obsnum) / f"{obsnum}.metafits"
    header = fits.getheader(metafits_file)
    pointing = tuple(float(header[key]) for key in ("RA", "DEC", "ALTITUDE"))
    if not all(np.isfinite(value) for value in pointing):
        raise ValueError(f"Non-finite pointing coordinates or elevation in {metafits_file}.")
    utc_date = header["DATE-OBS"][:10]
    return *pointing, utc_date


def fit_line_naive(x, y):
    """
    Unwarp can be incorrect when the phase wraps around > 180 or < -180, 
    so this naive fit is not used in the main code but is kept for intuitive reference.
    """
    slope, intercept = np.polyfit(x, y, 1)
    return slope, intercept


def fit_line_FFT(x, gains, n_channels):
    """
    Estimate the phase gradient from complex gains, then refine the linear fit.
    Return phases and fit coefficients in degrees for plotting.
    """
    if len(x) < 3:
        raise ValueError("At least three points are required to fit a line and evaluate its quality.")

    amplitude = np.abs(gains)
    weights = (amplitude.min() / amplitude) ** 2          # John Morgan (calc_quality.py): weight the gains by their amplitude**-2, to reduce the impact of erroneous solutions with very large gains.
    spectrum_input = np.zeros(n_channels, dtype=complex) 
    spectrum_input[x] = gains / amplitude * weights       # create a weighted spectrum input for FFT, with zeros for missing channels
    fft_size = 8 * n_channels                             # "padding": use a larger FFT size to improve frequency resolution
    peak = np.argmax(np.abs(np.fft.fft(spectrum_input, n=fft_size)))  # np.fft.fft returns the FFT of the input array.  why need the peak? 
    gradient = 2 * np.pi * np.fft.fftfreq(fft_size)[peak]    # np.fft.fftfreq(fft_size)[peak] returns the frequency corresponding to the peak index in the FFT output.  The gradient is then converted to degrees per channel as 2 * pi * frequency

    rotated = gains / amplitude * np.exp(-1j * gradient * x)  # 
    centre = np.angle(np.sum(weights * rotated))
    adjusted_phase = np.unwrap(np.angle(rotated * np.exp(-1j * centre)))
    correction, offset = np.polyfit(x, adjusted_phase, 1, w=weights)
    slope = gradient + correction
    intercept = centre + offset
    phases = adjusted_phase + centre + gradient * x
    return np.rad2deg(phases), np.rad2deg(slope), np.rad2deg(intercept)

def compute_residuals(x, y, slope, intercept):
    y_fit = slope * x + intercept
    return y - y_fit


def compute_frac_bad(sol_ref):
    """Fraction of referenced XX and YY gains that are zero or non-finite.
    Taken directly from calc_quality.py, with minor edits for python3 compatibility.
    """
    parallel_gains = sol_ref[..., (0, 3)]
    if parallel_gains.size == 0:
        raise ValueError("No XX or YY gains; cannot calculate frac_bad.")
    bad = ~np.isfinite(parallel_gains) | (parallel_gains == 0)
    return np.count_nonzero(bad) / parallel_gains.size


def compute_overall_spread(residuals, channel_counts):
    """Return the pooled XX/YY channel residual spread in degrees.

    As in calc_quality.py, use half the 83.3rd minus 16.7th percentile
    (semi-interhexile range), multiplied by n/(n-2), where n is the
    median number of valid channels per fitted tile and polarization.
    This is a robust spread, not a standard deviation or variance.
    https://github.com/angie-wasz/pipeline_software/blob/main/quality_scripts/calc_quality.py
    """
    if not residuals:
        raise ValueError("No valid phase fits; cannot calculate overall residual spread.")
    pooled = np.concatenate(residuals)
    lower, upper = np.percentile(pooled, [100 / 6, 500 / 6])
    n = np.median(channel_counts)
    return (upper - lower) / 2 * n / (n - 2)

def plot_fit(ax, x, y, slope, intercept, std_residuals, pol):
    """
    This plotting function is moastly written by AI.
    Plot solution (and fit results) for each tile using the same layout as autocal for easy comparison.
    """
    if pol == 'xx':
        color = 'cyan'  
        fit_color = 'blue'
    else:
        color = 'orange'
        fit_color = 'red'
    
    ax.plot(x, y, '.', color=color, markersize=0.5, alpha=0.3)
    if std_residuals is None:
        label = f"{pol.upper()}: insufficient data"
    else:
        ax.plot(x, slope * x + intercept, '-', color=fit_color, linewidth=0.3)
        label = f"{pol.upper()} std: {std_residuals:.1f} deg"
    ax.text(0.02, 0.97 if pol == 'xx' else 0.79, label,
            transform=ax.transAxes, color=fit_color, fontsize=4.5, va='top', ha='left')



def write_csv(output_dir, rows):
    with open(output_dir / 'phase_residuals_by_tile.csv', mode='w', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['obsnum', 'tile', 'pol', 'slope_deg_per_channel', 'intercept_deg',
                         'std_residuals_deg', 'n_points', 'flagged'])
        writer.writerows(rows)


def initialize_sql_table(output_dir):
    with sqlite3.connect(output_dir / 'phase_residuals.db') as conn:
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


def add_to_sql_table(output_dir, obsnum, tile, pol, std_residuals, n_points, flagged):
    with sqlite3.connect(output_dir / 'phase_residuals.db') as conn:
        conn.execute(
            "INSERT INTO phase_residuals (obsnum, tile, pol, std_residuals, n_points, flagged) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (obsnum, tile, pol, std_residuals, n_points, flagged),
        )

if __name__ == "__main__":
    obsnum, project_dir, earlier = parse_args()
    obs_dir = Path(project_dir) / str(obsnum)
    solution_name = f"{obsnum}_local_gleam_model_solutions_initial_ref.bin"
    if earlier:
        match = re.fullmatch(r"earlier_(\d{8}_\d{6})_" + re.escape(solution_name), earlier)
        if not match:
            raise ValueError(f"Expected an earlier referenced solution filename for {obsnum}: {earlier}")
        solution_file = obs_dir / earlier
        output_dir = obs_dir / f"earlier_calibration_quality_{match.group(1)}"
    else:
        solution_file = obs_dir / solution_name
        output_dir = obs_dir / "calibration_quality"

    sol_ref = read_ref_solution(solution_file)

    # hyperdrive should have averaged over the 74 time intervals, so the referenced solution is a single time interval, not 74.
    n_intervals = sol_ref.shape[0]
    if n_intervals != 1:
        raise ValueError(f"Expected one solution time interval, but found {n_intervals}.")

    n_tiles = sol_ref.shape[1]
    if n_tiles == 0:
        raise ValueError("The solution file contains no tiles.")
    frac_bad = compute_frac_bad(sol_ref)
    print(f"Fraction of invalid or zero referenced XX/YY gains: {frac_bad:.4f}")
    ra_deg, dec_deg, elevation_deg, utc_date = read_pointing(obsnum, project_dir)
    
    try:
        tile_names = read_tile_names(obsnum, project_dir, n_tiles)
    except Exception as error:      # the names are only labels for the plot: do not lose the results because of them
        print(f"WARNING: could not read the tile names ({error}); the plot will show tile numbers only.")
        tile_names = [f"tile {tile}" for tile in range(n_tiles)]

    if output_dir.exists() or output_dir.is_symlink():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        previous_dir = output_dir.with_name(f"{output_dir.name}_previous_{stamp}")
        if previous_dir.exists() or previous_dir.is_symlink():
            raise FileExistsError(f"Cannot preserve results; {previous_dir} already exists.")
        output_dir.rename(previous_dir)
        print(f"Previous results moved to: {previous_dir}")
    output_dir.mkdir()
    print(f"Output directory: {output_dir.resolve()}")

    # tile_names = read_tile_names(obsnum, project_dir, n_tiles)
    initialize_sql_table(output_dir)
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
    
    all_residuals = []
    channel_counts = []
    csv_rows = []
    # sol_ref has shape: (time interval, tile index, frequency channel, polarization)
    for tile in range(sol_ref.shape[1]):  # loop over tiles
        ax = axes.flat[tile]
        ax.set_title(f"{tile}: {tile_names[tile]}", fontsize=5.5, pad=2)
        ax.set_xlim(-0.5, sol_ref.shape[2] - 0.5)
        ax.tick_params(labelsize=4, length=1, pad=1)
        if tile % ncols != 0:
            ax.tick_params(labelleft=False)
        ax.grid(True, alpha=0.3)

        for pol, pol_index in (('xx', 0), ('yy', 3)):  
            gains = sol_ref[0, tile, :, pol_index]
            x = np.arange(len(gains))
            valid = np.isfinite(gains) & (np.abs(gains) > 0)
            x, gains = x[valid], gains[valid]
            n_points = len(x)

            if n_points < 3:
                print(f"Tile {tile}, polarization {pol} has fewer than three valid channels; cannot fit.")
                slope, intercept, std_residuals = None, None, None
                flagged = True
            
            else:
                y, slope, intercept = fit_line_FFT(x, gains, sol_ref.shape[2])
                residuals = compute_residuals(x, y, slope, intercept)
                std_residuals = np.std(residuals)
                all_residuals.append((residuals + 180) % 360 - 180)
                channel_counts.append(n_points)
                flagged = False 

            if flagged:
                y = np.rad2deg(np.angle(gains))
            
            plot_fit(ax, x, y, slope, intercept, std_residuals, pol)

            csv_rows.append([obsnum, tile, pol, slope, intercept, std_residuals, n_points, flagged])
            add_to_sql_table(output_dir, obsnum, tile, pol, std_residuals, n_points, flagged)

    fig.suptitle(f"Phase fits for obsid {obsnum}", fontsize=13)
    fig.supxlabel("Channel index", fontsize=8)
    fig.supylabel("Unwrapped phase (degrees)", fontsize=8)
    fig.subplots_adjust(left=0.035, right=0.995, bottom=0.04, top=0.94,
                        wspace=0.08, hspace=0.42)
    plot_file = output_dir / f"phase_fits_{obsnum}.png"
    fig.savefig(plot_file, dpi=400)
    plt.close(fig)
    print(f"Saved phase fits to {plot_file}")

    write_csv(output_dir, csv_rows)
    overall_spread = compute_overall_spread(all_residuals, channel_counts)
    with open(output_dir / 'phase_residuals_overall.csv', mode='w', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['obsnum', 'utc_date', 'ra_deg', 'dec_deg', 'elevation_deg', 'overall_spread_deg',
                         'fitted_tile_pols', 'valid_channel_residuals', 'frac_bad'])
        writer.writerow([obsnum, utc_date, ra_deg, dec_deg, elevation_deg, overall_spread,
                         len(channel_counts), sum(channel_counts), frac_bad])
    print(f"Overall phase residual spread: {overall_spread:.3f} degrees (phase_residuals_overall.csv)")
