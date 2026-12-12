"""Native background HandBrake job tool."""
name = 'transcode_tv_show'
description = "Queue movie or TV transcoding with HandBrakeCLI. Returns immediately; queued does not mean complete. Use status to inspect verified completion or cancel with job_id. Preserve the user's exact paths and selected preset. Blu-ray requests default to Blue-ray basic."
arguments = "action: start (default), plan, status, list, cancel. src_dir: absolute source folder. dst_root: absolute destination, defaults to user Videos. preset: exact HandBrake built-in/custom preset (DVD default; Blue-ray basic for Blu-ray). commit: false for plan only. job_id: for cancel. rf: optional quality override. show_name and season required for TV episodes. season_folder defaults true. "
def execute(args):
    from helpers.transcode_jobs import tool
    return tool(args, 'tv')
