import os
import traceback
from pathlib import Path

from unrpa import UnRPA, OutputDirectoryNotFoundError, ErrorExtractingFile


def extract_rpa_file(rpa: UnRPA, extract_all: bool = True):
    """
    解压rpa文件，可选只解压代码文件
    :param rpa:
    :param extract_all:
    :return:
    """
    rpa.log(UnRPA.error, f"Extracting files from {rpa.archive}.")
    if rpa.mkdir:
        rpa.make_directory_structure(rpa.path)
    if not os.path.isdir(rpa.path):
        raise OutputDirectoryNotFoundError(rpa.path)

    version = rpa.version() if rpa.version else rpa.detect_version()

    with open(rpa.archive, "rb") as archive:
        index = rpa.get_index(archive, version)
        total_files = len(index)
        for file_number, (path, data) in enumerate(index.items()):

            if not extract_all and not Path(path).suffix.lower() in [".rpyc", ".rpy"]:
                # 如果不匹配，直接跳过该文件
                continue

            try:
                rpa.make_directory_structure(
                    os.path.join(rpa.path, os.path.split(path)[0])
                )
                file_view = rpa.extract_file(
                    path, data, file_number, total_files, archive
                )
                with open(os.path.join(rpa.path, path), "wb") as output_file:
                    version.postprocess(file_view, output_file)
            except BaseException as error:
                if rpa.continue_on_error:
                    rpa.log(
                        0,
                        f"Error extracting from the archive, but directed to continue on error. Detail: "
                        f"{traceback.format_exc()}.",
                    )
                else:
                    raise ErrorExtractingFile(traceback.format_exc()) from error