#!/bin/bash
# This is written by AI (adopted from my code link_autocal_solution_flipbook.sh for calibration solution inspection in one folder-- too many files, inconvient).
# Usage: link_autocal_solution_by_list.sh [-e] <project name> <list path>
# -e links earlier solutions instead of the current solutions.
# Relative list paths are inside the project; relative project paths use MYSCRATCH.


earlier=
if [[ "$1" == "-e" ]]; then
    earlier=1
    shift
fi

if [[ $# -ne 2 || "$1" == -* ]]; then
    echo "Usage: $0 [-e] <project name> <list path>" >&2
    exit 1
fi

project=${MYSCRATCH}/$1
list=${project}/$2

project=$(cd "${project}" && pwd -P) || exit 1 echo "ERROR: Cannot access project: ${project}" >&2

if [[ ! -d "${project}" || ! -r "${project}" ]]; then
    echo "ERROR: Cannot access project: ${project}" >&2
    exit 1
fi

if [[ ! -f "${list}" || ! -r "${list}" ]]; then
    echo "ERROR: Cannot read list: ${list}" >&2
    exit 1
fi

list_name=$(basename "${list}" .txt)
[[ -n "${earlier}" ]] && list_name="${list_name}_earlier"
inspect_dir="${project}/autocal_inspect/${list_name}"
mkdir -p "${inspect_dir}/phases" "${inspect_dir}/amps" || exit 1

shopt -s nullglob
while IFS= read -r obsid || [[ -n "${obsid}" ]]; do
    [[ -z "${obsid}" || "${obsid}" == \#* ]] && continue
    if [[ ! "${obsid}" =~ ^[0-9]+$ ]]; then
        echo "ERROR: Invalid obsid in ${list}: ${obsid}" >&2
        exit 1
    fi

    for kind in phases amps; do
        plot="${obsid}_local_gleam_model_solutions_initial_ref_${kind}.png"
        if [[ -n "${earlier}" ]]; then
            plots=("${project}/${obsid}"/earlier_*_"${plot}")
        else
            plots=("${project}/${obsid}/${plot}")
        fi
        if [[ ${#plots[@]} -eq 0 ]]; then
            echo "WARNING: No earlier ${kind} plots found for ${obsid}" >&2
        fi
        for plot_path in "${plots[@]}"; do
            plot="${plot_path##*/}"
            link="${inspect_dir}/${kind}/${plot}"
            if [[ ! -f "${plot_path}" ]]; then
                echo "WARNING: Plot not found: ${plot_path}" >&2
            elif [[ -e "${link}" || -L "${link}" ]]; then
                echo "Already exists; skipping: ${link}"
            else
                ln -s "../../../${obsid}/${plot}" "${link}" || exit 1
                echo "Linked: ${link}" >&2
            fi
        done
    done
done < "${list}"

echo "Inspection folder: ${inspect_dir}"
