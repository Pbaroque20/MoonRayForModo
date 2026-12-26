# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Shared filename metadata for graph UI and portable material assets."""
import os
import re

# The image files a graph's nodes are given: the file chooser's Textures filter (image_filter), and what the graph editor
# takes of the files dropped on it (named_as_image, dropped).
IMAGE_SUFFIXES=('.exr','.tx','.hdr','.png','.jpg','.jpeg','.tif','.tiff','.tga','.bmp','.dds','.pic','.rat')


def image_filter():
    """The file chooser's filter for an image: Textures, or any file."""
    return 'Textures (%s);;All files (*)'%' '.join('*'+suffix for suffix in IMAGE_SUFFIXES)


def named_as_image(path):
    """Whether a file's name is an image's: all that is asked of files while they are dragged, nothing of the disk."""
    return os.path.splitext(path)[1].lower() in IMAGE_SUFFIXES


def dropped(paths):
    """Files let go over the graph editor, as (images, left out): the image files, ordered as Explorer orders names (wood_2
    before wood_10), and the names of the rest, folders among them."""
    images=[path for path in paths if named_as_image(path) and os.path.isfile(path)]
    def order(path):return [int(part) if index%2 else part.casefold() for index,part in enumerate(re.split('([0-9]+)',path))]
    return sorted(images,key=order),[os.path.basename(path.rstrip('/\\')) or path for path in paths if path not in images]


def left_out(names):
    """What is said of files dropped and not taken: their names, three at most."""
    return 'Left out, not %s: %s'%('an image' if len(names)==1 else 'images',', '.join(names[:3])+(' and %d more'%(len(names)-3) if len(names)>3 else ''))


def file_parameter(spec):
    return spec.get('type') in ('String','StringVector') and (
        'FLAGS_FILENAME' in spec.get('flags','') or spec.get('name')=='file' or
        str(spec.get('comment','')).lower().startswith('filename that points to'))
