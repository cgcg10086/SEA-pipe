#!/bin/python3
# This script makes the following plots:
# 	1. Calibration spread (degree) on sky map
# 	2. Calibration spread + Ionosphere triage median vs obsnum
# Also saves a combined CSV of calibration and ionosphere statistics.
# will add more plots later.
# usage: singularity exec $GXCONTAINER python3 plot_calibration_quality_and_ionsphere.py <project_name> <obsnum_list.txt>


import h5py
import numpy as np
import os
import csv
import matplotlib.pyplot as plt
import argparse
from astropy.time import Time


def usage():
    print("Usage: python3 plot_calibration_quality_and_ionsphere.py <project_name> <obsnum_list.txt>")
    print("Example: python3 plot_calibration_quality_and_ionsphere.py myproject obsnum_list.txt")

def read_calibration_spread(obsnum, project_dir):
    """
    the calibration results are stored in obsnum/calibration_quality/ 
    the tile-by-tile quality is in "phase_residuals_by_tile.csv" (not used here)
    the overall qualityis stored in "phase_residuals_overall.csv" (used here)
        useful columns: obsnum, RA, Dec, elevation, overall_spread, frac_bad
    """
    # open phase_residuals_overall.csv and read the columns of interest
    csv_file = os.path.join(project_dir, str(obsnum), "calibration_quality", "phase_residuals_overall.csv")
    if not os.path.exists(csv_file):
        print(f"{obsnum} have no {csv_file}.")
        return None 
    else:
        with open(csv_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                obsnum = int(row['obsnum'])
                ra = float(row['ra_deg'])
                dec = float(row['dec_deg'])
                elevation = float(row['elevation_deg'])
                overall_spread = float(row['overall_spread_deg'])
                frac_bad = float(row['frac_bad'])
                return obsnum, ra, dec, elevation, overall_spread, frac_bad

def plot_calibration_spread_sky_map(obsnum_list, project_dir, list_name):
    """
    plot each obsnum's calibration spread on sky map 
    """

    ra_list = []
    dec_list = []
    spread_list = []
    for obsnum in obsnum_list:
        result = read_calibration_spread(obsnum, project_dir)
        if result is not None:
            obsnum, ra, dec, elevation, overall_spread, frac_bad = result
            ra_list.append(ra)
            dec_list.append(dec)
            spread_list.append(overall_spread)

    # plot calibration spread on sky map
    fig, ax = plt.subplots(figsize=(10, 5))
    sc = ax.scatter((np.asarray(ra_list) % 360) / 15, dec_list, c=spread_list, cmap='viridis', marker='o', s=10)
    ax.set_xlim(0, 24)
    ax.set_ylim(-90, 90)
    ax.set_xticks(np.arange(0, 25, 4))
    ax.set_yticks(np.arange(-90, 91, 30))
    ax.grid(True)
    ax.set_xlabel('RA (hours)')
    ax.set_ylabel('Dec (deg)')
    fig.colorbar(sc, ax=ax, label='Calibration Spread (deg)')
    ax.set_title(f' Calibration Phase Solution Linear Fit Residual Spread (deg)\n{list_name}')
    fig.savefig(os.path.join(project_dir, f'calibration_spread_sky_map_{list_name}.png'))
    plt.close(fig)

def read_ionosphere_median(obsnum, project_dir):
    """
    Read the signed median from obsnum/obsnum_ionodiff.csv.
    """
    csv_file = os.path.join(project_dir, str(obsnum), f"{obsnum}_ionodiff.csv")
    if not os.path.exists(csv_file): 
        print(f"{obsnum} have no {csv_file}.")
        return None 
    else:
        with open(csv_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                obsnum = int(row['#obsid'])
                median = float(row['median'])
                # peak = float(row['peak'])
                # std = float(row['std'])
                # median_abs_diff_deg = float(row['median_abs_diff_deg'])
                # return obsnum, median, peak, std, median_abs_diff_deg
                return obsnum, median

def write_combined_statistics(obsnum_list, project_dir, list_name):
    required_calibration_columns = [
        'ra_deg', 'dec_deg', 'elevation_deg', 'overall_spread_deg',
        'fitted_tile_pols', 'valid_channel_residuals', 'frac_bad',
    ]
    calibration_columns = required_calibration_columns.copy()
    ionosphere_columns = ['median', 'peak', 'std', 'median_abs_diff_deg']
    rows = []

    def read_row(path, obsnum, id_column, required_columns):
        try:
            with open(path, newline='') as f:
                reader = csv.DictReader(f)
                if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)):
                    raise ValueError(f'Invalid CSV header in {path}')
                missing = set(required_columns) - set(reader.fieldnames)
                if missing:
                    raise ValueError(f'Missing columns in {path}: {", ".join(sorted(missing))}')
                row = next(reader, None)
                if row is None or None in row or any(value is None for value in row.values()):
                    raise ValueError(f'Invalid or missing data row in {path}')
                if next(reader, None) is not None:
                    raise ValueError(f'Expected one data row in {path}')
                if int(row[id_column]) != int(obsnum):
                    raise ValueError(f'Obsnum in {path} does not match {obsnum}')
                return row
        except FileNotFoundError:
            print(f'{obsnum} have no {path}.')
            return None

    for obsnum in obsnum_list:
        calibration_path = os.path.join(project_dir, str(obsnum), 'calibration_quality',
                                        'phase_residuals_overall.csv')
        ionosphere_path = os.path.join(project_dir, str(obsnum), f'{obsnum}_ionodiff.csv')
        calibration = read_row(calibration_path, obsnum, 'obsnum', ['obsnum'] + required_calibration_columns)
        ionosphere = read_row(ionosphere_path, obsnum, '#obsid', ['#obsid', 'median', 'peak', 'std'])
        failed_solution = os.path.join(
            project_dir, str(obsnum),
            f'{obsnum}_local_gleam_model_solutions_initial_ref_failed.bin',
        )
        row = {
            'obsnum': obsnum,
            'autocal_qc_failed_file_present': 'yes' if os.path.isfile(failed_solution) else 'no',
        }
        if calibration is not None:
            for key, value in calibration.items():
                if key != 'obsnum':
                    if key not in calibration_columns:
                        calibration_columns.append(key)
                    row[key] = value
        if ionosphere is not None:
            for key, value in ionosphere.items():
                if key != '#obsid':
                    if key not in ionosphere_columns:
                        ionosphere_columns.append(key)
                    row[f'ionosphere_{key}'] = value
        rows.append(row)

    output_path = os.path.join(project_dir, f'calibration_ionosphere_statistics_{list_name}.csv')
    columns = ['obsnum', 'autocal_qc_failed_file_present'] + calibration_columns + [f'ionosphere_{key}' for key in ionosphere_columns]
    if len(columns) != len(set(columns)):
        raise ValueError('Calibration and ionosphere column names conflict in the combined CSV')
    with open(output_path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f'Combined statistics written to {output_path}')

def plot_cal_spread_and_ionosphere_median_vs_obsnum(obsnum_list, project_dir, list_name):
    """
    plot calibration spread and ionosphere median vs obsnum
    when wide spread is due to ionosphere quick changes, there should be a correlation between the two curves.
    plot them on the same figure for easy comparison. 
    """
    obsnum_list_sorted = sorted(obsnum_list, key=int)
    spread_list = []
    median_list = []
    missing_spread = []
    missing_median = []
    for obsnum in obsnum_list_sorted:
        cal_result = read_calibration_spread(obsnum, project_dir)
        iono_result = read_ionosphere_median(obsnum, project_dir)
        if cal_result is None:
            spread_list.append(np.nan)
            missing_spread.append(int(obsnum))
        else:
            spread_list.append(cal_result[4])
        if iono_result is None:
            median_list.append(np.nan)
            missing_median.append(int(obsnum))
        else:
            median_list.append(iono_result[1])

    obsnums = [int(obsnum) for obsnum in obsnum_list_sorted]
    group_starts = [0]
    for i in range(1, len(obsnums)):
        if obsnums[i] - obsnums[i - 1] > 24 * 60 * 60:
            group_starts.append(i)
    group_ends = group_starts[1:] + [len(obsnums)]

    figure_height = 4 * len(group_starts) + 1.5
    fig, axes = plt.subplots(len(group_starts), 1, figsize=(14, figure_height),
                             sharey=True, squeeze=False)
    missing_spread_set = set(missing_spread)
    missing_median_set = set(missing_median)
    legend_handles = {}
    for group_number, (ax, start, end) in enumerate(zip(axes[:, 0], group_starts, group_ends), start=1):
        group_obsnums = obsnums[start:end]
        ax.plot(group_obsnums, spread_list[start:end], label='Calibration Spread (deg)', marker='o', linestyle='none')
        ax.plot(group_obsnums, median_list[start:end], label='Ionosphere Median (deg)', marker='x', linestyle='none')
        group_missing_spread = [obsnum for obsnum in group_obsnums if obsnum in missing_spread_set]
        group_missing_median = [obsnum for obsnum in group_obsnums if obsnum in missing_median_set]
        if group_missing_spread:
            ax.scatter(group_missing_spread, np.zeros(len(group_missing_spread)), color='red',
                       marker='v', label='Missing calibration (shown at 0)')
        if group_missing_median:
            ax.scatter(group_missing_median, np.zeros(len(group_missing_median)), color='purple',
                       marker='^', label='Missing ionosphere (shown at 0)')
        if group_obsnums:
            start_date = Time(group_obsnums[0], format='gps').utc.isot[:10]
            end_date = Time(group_obsnums[-1], format='gps').utc.isot[:10]
            date_label = start_date if start_date == end_date else f'{start_date} to {end_date}'
            ax.set_title(f'Night {group_number}\n{date_label} UTC')
        else:
            ax.set_title('No observations')
        ax.set_xlabel('Obsnum')
        ax.set_ylabel('Calibration Spread and ionosphere triage Median (deg)')
        handles, labels = ax.get_legend_handles_labels()
        legend_handles.update(zip(labels, handles))

    fig.suptitle(f'Calibration Phase Solution Linear Fit Residual\'s Spread and Ionosphere triage test\'s Median vs Obsnum\n{list_name}')
    fig.legend(legend_handles.values(), legend_handles.keys(), loc='upper center',
               bbox_to_anchor=(0.5, 1 - 0.7 / figure_height), ncol=2)
    fig.tight_layout(rect=(0, 0, 1, 1 - 1.5 / figure_height))
    fig.savefig(os.path.join(project_dir, f'calibration_spread_and_ionosphere_median_vs_obsnum_{list_name}.png'))
    plt.close(fig)


def arg_parse():
    parser = argparse.ArgumentParser(description='Plot calibration quality and ionosphere median.')
    parser.add_argument('project_name', type=str, help='Project name under $MYSCRATCH.')
    parser.add_argument('obsnum_list', type=str, help='Obsnum list file inside the project directory.')
    args = parser.parse_args()
    scratch = os.environ.get('MYSCRATCH')
    if not scratch:
        parser.error('MYSCRATCH is not set.')
    if os.path.isabs(args.project_name):
        parser.error('project_name must be relative to MYSCRATCH.')
    return os.path.join(scratch, args.project_name), args.obsnum_list

if __name__ == "__main__":
    project_dir, obsnum_list_file = arg_parse()

    with open(os.path.join(project_dir, obsnum_list_file), 'r') as f:
        obsnum_list = [line.strip() for line in f.readlines()]

    list_name = os.path.splitext(os.path.basename(obsnum_list_file))[0]
    write_combined_statistics(obsnum_list, project_dir, list_name)
    plot_calibration_spread_sky_map(obsnum_list, project_dir, list_name)
    plot_cal_spread_and_ionosphere_median_vs_obsnum(obsnum_list, project_dir, list_name)
