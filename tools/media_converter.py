"""Native background FFmpeg conversion tool."""
name = 'convert_media'
description = 'Convert local audio/video in a persistent background queue using FFmpeg. Supports mp4, mkv, mov, avi, webm, mp3, wav, flac, ogg, m4a, aac; separate-eye stereo sources support sbs, tab and anaglyph. Returns a queued job, not a completion claim. Outputs are verified; existing files are never overwritten.'
arguments = 'action: start, plan, status, list, cancel. input_path: absolute existing source file. output_format: target format (mp4 default). output_path: optional absolute output filename. mode: 2d (default), sbs, tab, anaglyph. job_id: for cancel. commit: false for dry plan.'
def execute(args):
    from helpers.transcode_convert import tool
    return tool(args)
