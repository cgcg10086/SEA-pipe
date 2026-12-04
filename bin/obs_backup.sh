#! /bin/bash
# compress results to backup in Acacia
# author: cgcg10086@gmail.com

usage() {
echo "This script submits SLURM jobs to compress and backup results for each observation in the input list. It will submit a job array with one task for each obsid.
    
Usage: $(basename "$0") [OPTIONS] obsinp 

Options:
    -d jobid     : SLURM JobID of the job whose successful completion is required before this job starts. Default is no dependency.
    -p project   : (Required) Basename of the project directory. Do not type "/" in front of the project directory name. 
    -t           : Test mode. Don't submit job, just make the batch file and then return the submission command.
    -h           : Print this help message and exit.
    obsinp       : (Required) The ObsID(s) to process, or a text file of obsids (newline separated). If specifying multiple obsids, they should be separated by spaces.

Example: $(basename "$0") -p my_project obs1 obs2 obs3
         $(basename "$0") -p my_project obs_list.txt"
}

# define some colors and formats to print to screen  
def_colors() {
    BRED='\033[91m'           # Bright Red
    BGRN='\033[92m'           # Bright Green
    BYLW='\033[93m'           # Bright Yellow
    BBLU='\033[94m'           # Bright Blue
    BMAG='\033[95m'           # Bright Magenta
    BCYN='\033[96m'           # Bright Cyan
    BWHT='\033[97m'           # Bright White

    # Bold
    BLD='\033[1m'

    # Reset formatting
    RST='\033[0m'
}

sanity_checks() {
    if [[ -z "${project_dir}" ]] || [[ -z "${obsinp}" ]]; then
        echo -e "${BLD}${BRED}$(date '+%Y-%m-%d %H:%M:%S') # Error: Project directory or observation input not specified. Use the -p option to specify the project directory and provide observation IDs." 1>&2 
        usage
        exit 1
    fi

    # check log files 
    # if [[ ! -f "${std_logs}" ]]; then
    #     echo -e "${BLD}${BRED}$(date '+%Y-%m-%d %H:%M:%S') # Error: Log file ${std_logs} does not exist." 1>&2 
    #     exit 1
    # fi

    project_dir="${GXSCRATCH}/${project_dir}"  # use absolute path for project directory 

    if [[ ! -d "${project_dir}" ]]; then
        echo -e "${BLD}${BRED}$(date '+%Y-%m-%d %H:%M:%S') # Error: Project directory ${project_dir} does not exist." 1>&2 
        return 1
    fi

    cd "${project_dir}" || return 1

    # read obsids from the input file into an array, or treat the input as a single obsid
    if [[ -f "${obsinp}" ]]; then
        mapfile -t obsid_array < "${obsinp}" # read obsids from the file ${obsinp} into an array called "obsid_array"
    else
        obsid_array=("${obsinp}") # if ${obsinp} is not a file, treat it as a single obsid and put it into an array
    fi  

    for obsid in "${obsid_array[@]}"; do  # validate that all the obsids are integers
        if ! [[ "${obsid}" =~ ^[0-9]+$ ]]; then
            echo -e "${BLD}${BRED}$(date '+%Y-%m-%d %H:%M:%S') # Error: ObsID ${obsid} is not a valid integer." 1>&2 
            return 1
        fi
    done
}

submit_job() {
    # if te number of obsids is greater than 1, submit a job array, otherwise submit a single job
    if [[ ${#obsid_array[@]} -gt 1 ]]; then
        jobarray="--array=1-${#obsid_array[@]}" # Create a job array with indices from 1 to the number of obsids
        if [[ -n "${dep_jobid}" ]]; then        # if the user provided a dependency job ID, set the dependency for the job array
            depend="--dependency=aftercorr:${dep_jobid}" # Wait for the corresponding task to complete successfully.
        fi
    else
        jobarray="" # no job array needed for a single obsid
        if [[ -n "${dep_jobid}" ]]; then
            depend="--dependency=afterok:${dep_jobid}" # set the dependency for the single job
        fi
    fi

    maxtime="--time=01:00:00" 

    script="${GXSCRIPT}/backup_${obsinp}.sh" # create a unique script name based on the input obsids

    # Each -e supplies a replacement rule.  The g means replace all occurrences on each line.
    cat "${GXBASE}/templates/backup.tmpl" | sed -e "s:OBSINP:${obsinp}:g" \
                                                -e "s:PROJECT_DIR:${project_dir}:g" > "${script}"
                                            
    chmod 755 "${script}" # make the script executable

    output="${GXLOG}/slurm_logs/backup_${obsinp}.o%A" # %A is the job ID
    error="${GXLOG}/slurm_logs/backup_${obsinp}.e%A"

    if [[ -n "${jobarray}" ]]; then
            output="${output}_%a"  # %a is the array index
            error="${error}_%a"
    fi

    echo '#!/bin/bash --login' > "${script}_job.sh"
    echo "source ${GXPROFILE}" >> "${script}_job.sh"
    echo "export FI_CXI_DEFAULT_VNI=$(od -vAn -N4 -tu < /dev/urandom | tr -d ' ')" >> "${script}_job.sh"  # not sure what this means
    # echo "srun singularity run ${GXCONTAINER} ${script}" >> "${script}_job.sh"
    printf 'srun bash --login %q\n' "${script}" >> "${script}_job.sh"  # use bash --login instead of singularity run to avoid issues with rclone

    chmod 755 "${script}_job.sh"

    sub="sbatch --begin=now ${maxtime} --mem=24G --cpus-per-task=14 ${GXTASKLINE} --clusters=${GXCLUSTER} --account=${GXACCOUNT} --partition=${GXSTANDARDQ} --job-name=backup_${obsinp} ${jobarray} --output=${output} --error=${error} ${depend} ${script}_job.sh"
    
    if [[ -n "${test}" ]]; then
        echo -e "${BLD}${BCYN}$(date '+%Y-%m-%d %H:%M:%S') # TEST #${RST} The SLURM batch script is ${script}"
        echo -e "${BLD}${BCYN}$(date '+%Y-%m-%d %H:%M:%S') # TEST #${RST} Submission command: ${sub}"
        return 0
    fi
    
    # Submit the SLURM job and capture the job ID. 
    # The extra check is suggested by AI -- I'm not sure if it's necessary but it doesn't change the production code... 
    submission_output=$(${sub}) || {
        echo "Error: SLURM job submission failed." >&2
        return 1
    }
    read -r -a jobid <<< "${submission_output}"
    jobid="${jobid[3]}"
    if ! [[ "${jobid}" =~ ^[0-9]+$ ]]; then
        echo "Error: SLURM returned an invalid job ID: ${submission_output}" >&2
        return 1
    fi
    echo -e "${BLD}${BCYN}$(date '+%Y-%m-%d %H:%M:%S') # INFO #${RST} Submission command: ${sub}"

    # Record the submission in the processing database.
    if [[ "${GXTRACK}" = "track" ]]; then
        # Rename the error and output shell variables as we now know the jobid.
        error="${error//%A/${jobid}}"
        output="${output//%A/${jobid}}"

        for i in $(seq "${#obsid_array[@]}"); do
            "${GXBASE}/sea_src/bin/track_task.py" queue --jobid=${jobid} --taskid=${i} --task='backup' --submission_time=$(date +%s) \
                --batch_file=${script}_job.sh --obs_id=${obsid_array[$((i-1))]} --stderr=${error//%a/${i}} --stdout=${output//%a/${i}}
        done
    fi

    # Do not echo anything after the jobid - it has to be the last word printed to stdout, without a full-stop.
    # Do not redirect the stdout to stderr.
    # This is used to capture the jobid in the auto_process.sh script.
    echo -e "${BLD}${BCYN}$(date '+%Y-%m-%d %H:%M:%S') # INFO #${RST} Submitted ${script} as ${jobid}"
}

# I haven't understood how this works yet, will check back later.
tidy-up_log_files() {
    if [[ -f "${std_logs}" ]]; then
        sed -i 's/\x1b\[[0-9;]*m//g' "${std_logs}"
        # The auto_process.sh script sets the TEMP_LOG_FILE environment variable to the log file name.
        # It also captures all the stdout and stderr of this script to its own log file and deletes this file after the script finishes.
        if [[ -z "${TEMP_LOG_FILE}" ]]; then # Print the log file location if TEMP_LOG_FILE is not set.
            echo -e "${BLD}${BCYN}$(date '+%Y-%m-%d %H:%M:%S') # INFO #${RST} Logs are stored in ${std_logs}."
        fi
    fi
}


main() {
    dep_jobid=
    depend=
    test=

    # parse command-line arguments
    while getopts ":p:d:th" opt; do   # A colon after an option means it requires an argument.
        case ${opt} in            # case means "match the value of ${opt} against the following patterns"
            d )
                dep_jobid="${OPTARG}"         # job will run after the job with this jobid has completed successfully.
            ;;
            p )                  
                project_dir="${OPTARG}"        # OPTARG is a special variable that holds the argument value for the current option. Here, it is used to set the project directory.
            ;;                                     # ;; ends a case branch. 
            t )
                test=yes
            ;;
            h)
                usage
                exit 0
            ;;
            \? )
                echo "Invalid option: -${OPTARG}" 1>&2
                usage
                exit 1
            ;;
            : )
                echo "Option -${OPTARG} requires an argument." 1>&2
                usage
                exit 1
            ;;
        esac  # esac ends the case statement. 
    done

    shift $((OPTIND -1))  # shift the positional parameters to the left by the number of options processed. This removes the options from the positional parameters, leaving only the non-option arguments.
    obsinp="$@"  # assign all remaining positional parameters (non-option arguments) to obsinp. This allows the script to handle multiple obsids or a single obsid.
               
    sanity_checks
    exit_code=$?
    if [[ "${exit_code}" -ne 0 ]]; then # If sanity_checks failed, tidy up the log files and exit with the same exit code.
        tidy-up_log_files
        exit "${exit_code}"
    fi
    echo -e "${BLD}${BGRN}$(date '+%Y-%m-%d %H:%M:%S') # LOG # All sanity checks in obs_backup.sh passed.${RST}"

    submit_job
    exit_code=$?
    tidy-up_log_files # Tidy up the log files regardless of the exit code.
    if [[ "${exit_code}" -ne 0 ]]; then
        exit "${exit_code}"
    fi
}

    
def_colors # Call the function to define colors and formats

main "$@"  # Call the main function and pass it all command-line arguments
 
