import os
import sys

_HEIF_REGISTERED = False

def _ensure_imaging():
    global _HEIF_REGISTERED
    from PIL import Image
    if not _HEIF_REGISTERED:
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
            _HEIF_REGISTERED = True
        except ImportError:
            pass
    return Image

# The list of supported output formats
MASTER_FORMATS = ['JPEG', 'PNG', 'WEBP', 'BMP', 'TIFF', 'HEIC']

name = "convert_image"
description = "Converts an image file to a different format (JPEG, PNG, WEBP, BMP, TIFF, HEIC)."
arguments = """  path: The absolute path of the image file to convert.
  output_format: The target format to convert the image to (JPEG, PNG, WEBP, BMP, TIFF, HEIC)."""

def execute(args):
    try:
        path = args.get("path")
        output_format = args.get("output_format")
        if not path or not output_format:
            return "Error: Both 'path' and 'output_format' arguments are required for convert_image."
        
        path = os.path.expanduser(path.strip())
        if (path.startswith('"') and path.endswith('"')) or (path.startswith("'") and path.endswith("'")):
            path = path[1:-1].strip()
            
        if not os.path.exists(path):
            return f"Error: Input file '{path}' does not exist."
            
        output_format = output_format.strip().upper()
        if output_format not in MASTER_FORMATS:
            return f"Error: Unsupported output format '{output_format}'. Supported formats are: {', '.join(MASTER_FORMATS)}"
            
        Image = _ensure_imaging()
        with Image.open(path) as img:
            # Handle transparency when converting transparent formats to JPEG
            if output_format == 'JPEG' and img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new("RGB", img.size, (255, 255, 255))
                img_rgba = img.convert("RGBA")
                background.paste(img_rgba, mask=img_rgba.split()[3])
                img = background
            elif output_format == 'JPEG' and img.mode != 'RGB':
                img = img.convert('RGB')

            # Build the output path
            base_name = os.path.splitext(path)[0]
            ext = 'jpg' if output_format == 'JPEG' else output_format.lower()
            output_path = f"{base_name}.{ext}"

            # Pillow registers HEIC as 'HEIF' internally for the encoder
            save_format = 'HEIF' if output_format == 'HEIC' else output_format

            # Save the file
            img.save(output_path, save_format)
            return f"Success: Converted and saved image to '{output_path}'"

    except Exception as e:
        return f"Error converting image: {e}"

def get_source_format(file_path):
    """
    Identifies the source format of the file based on its extension.
    """
    ext = os.path.splitext(file_path)[1].lower().strip('.')
    if ext in ('jpg', 'jpeg'):
        return 'JPEG'
    if ext in ('heic', 'heif'):
        return 'HEIC'
    return ext.upper()

def convert_image(input_path, output_format):
    """
    Converts the image and handles transparency if saving to JPEG.
    """
    try:
        Image = _ensure_imaging()
        with Image.open(input_path) as img:
            # Handle transparency when converting transparent formats to JPEG
            if output_format == 'JPEG' and img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new("RGB", img.size, (255, 255, 255))
                img_rgba = img.convert("RGBA")
                background.paste(img_rgba, mask=img_rgba.split()[3])
                img = background
            elif output_format == 'JPEG' and img.mode != 'RGB':
                img = img.convert('RGB')

            # Build the output path
            base_name = os.path.splitext(input_path)[0]
            ext = 'jpg' if output_format == 'JPEG' else output_format.lower()
            output_path = f"{base_name}.{ext}"

            # Pillow registers HEIC as 'HEIF' internally for the encoder
            save_format = 'HEIF' if output_format == 'HEIC' else output_format

            # Save the file
            img.save(output_path, save_format)
            print(f"\n[Success] Converted and saved to: {output_path}")

    except Exception as e:
        print(f"\n[Error] Failed to convert image: {e}")

def main():
    print("=== Interactive Image Converter ===")
    
    # 1. Loop to get a valid file path
    while True:
        user_input = input("\nEnter the image file path (or 'q' to quit): ").strip()
        
        # Strip outer quotes that may appear from dragging and dropping
        file_path = user_input.strip('\'"')
        
        if file_path.lower() == 'q':
            print("Exiting converter.")
            sys.exit(0)

        if os.path.isfile(file_path):
            break
        else:
            print("Error: The file path provided does not exist. Please try again.")

    # Determine the source format
    src_format = get_source_format(file_path)

    # Dynamically filter out the source format from the options list
    available_formats = [fmt for fmt in MASTER_FORMATS if fmt != src_format]

    if not available_formats:
        print("The source format is not currently supported for dynamic conversion.")
        sys.exit(1)

    print(f"\nDetected format: {src_format}")
    print("Select target format:")
    for idx, fmt in enumerate(available_formats, start=1):
        print(f" {idx}. {fmt}")

    # 2. Loop to get a valid target format selection
    while True:
        choice = input(f"Choose an option (1-{len(available_formats)}): ").strip()
        if choice.isdigit():
            choice_idx = int(choice) - 1
            if 0 <= choice_idx < len(available_formats):
                target_format = available_formats[choice_idx]
                break
        print("Invalid selection. Please choose a valid number from the list.")

    # 3. Convert the file
    convert_image(file_path, target_format)
    
    # 4. Exit the program
    print("\nProcess complete. Closing program...")
    sys.exit(0)

if __name__ == "__main__":
    main()