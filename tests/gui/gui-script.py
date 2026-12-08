# Runs inside GIMP on a Broadway display (tests/gui/start.sh). Opens the
# synthetic facade of tests/synth.py (GUI_IN/facade.pfm), or the photo
# GUI_PHOTO scaled to 640 pixels across when it is given, and:
#
#   GUI_MODE=menu    runs nothing: the test opens Image > Transform
#   GUI_MODE=dialog  runs Image > Transform > Auto Perspective... with its dialog,
#                    as from the menu
#
# When the dialog is closed (or the test has looked at the menu), writes
# the status, the image size, the layers and a checksum of the pixels
# before and after to GUI_OUT/result.txt. After the dialog it then waits
# until the image changes (the test presses Ctrl+Z on the canvas) or
# GUI_OUT/undone exists, and writes whether it changed, its size, layers,
# whether its pixels are those from before the plug-in ran, and whether
# it is dirty, to GUI_OUT/undo.txt. Then it waits for GUI_OUT/done (the
# test takes its screenshots meanwhile) and quits GIMP.
#
# Copyright 2026 David
# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import os
import time

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('Gegl', '0.4')
from gi.repository import Gegl, Gimp, Gio  # noqa: E402

out = os.environ['GUI_OUT']
inp = os.environ['GUI_IN']
mode = os.environ.get('GUI_MODE', 'dialog')
photo = os.environ.get('GUI_PHOTO', '')
pdb = Gimp.get_pdb()


def write(name, lines):
    with open(os.path.join(out, name + '.tmp'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    os.rename(os.path.join(out, name + '.tmp'), os.path.join(out, name))


def wait(name, seconds=300):
    t = time.time()
    while not os.path.exists(os.path.join(out, name)) and time.time() - t < seconds:
        time.sleep(0.5)


def open_facade():
    with open(os.path.join(inp, 'facade.pfm'), 'rb') as f:
        f.readline()
        w, h = map(int, f.readline().split())
        f.readline()
        data = f.read(w * h * 4)
    row = w * 4
    top = b''.join(data[(h - 1 - y) * row:(h - y) * row] for y in range(h))
    image = Gimp.Image.new_with_precision(w, h, Gimp.ImageBaseType.RGB, Gimp.Precision.U8_NON_LINEAR)
    layer = Gimp.Layer.new(image, 'facade', w, h, Gimp.ImageType.RGB_IMAGE, 100.0,
                           Gimp.LayerMode.NORMAL)
    image.insert_layer(layer, None, 0)
    buf = layer.get_buffer()
    buf.set(Gegl.Rectangle.new(0, 0, w, h), 'Y float', top)
    buf.flush()
    image.clean_all()
    return image


def checksum(image):
    s = hashlib.sha256()
    for layer in image.get_layers():
        buf = layer.get_buffer()
        ext = buf.get_extent()
        s.update(b'%d %d %d %d' % (ext.x, ext.y, ext.width, ext.height))
        s.update(buf.get(ext, 1.0, "R'G'B'A u8", Gegl.AbyssPolicy.NONE))
    return s.hexdigest()


def open_photo(path, width=640):
    image = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(path))
    image.scale(width, round(image.get_height() * width / image.get_width()))
    # an image loaded through the PDB comes with its undo disabled (Edit >
    # Undo stays greyed out after the plug-in); a user's File > Open has
    # it enabled, and the undo test needs it
    while not image.undo_is_enabled():
        image.undo_enable()
    image.clean_all()
    return image


image = open_photo(photo) if photo else open_facade()
display = Gimp.Display.new(image)
Gimp.displays_flush()
before = checksum(image)
write('ready', ['ready'])

if mode == 'menu':
    wait('check')
    write('result.txt', ['layers %d' % len(image.get_layers())])
else:
    proc = pdb.lookup_procedure('plug-in-auto-perspective')
    time.sleep(2)
    config = proc.create_config()
    config.set_property('run-mode', Gimp.RunMode.INTERACTIVE)
    config.set_property('image', image)
    config.set_core_object_array('drawables', image.get_selected_drawables())
    result = proc.run(config)
    Gimp.displays_flush()
    ok = result.index(0) == Gimp.PDBStatusType.SUCCESS
    write('result.txt', ['status %s' % result.index(0).value_nick,
                         'fit %s' % (result.index(1) if ok else '-'),
                         'mode %s' % (result.index(6) if ok else '-'),
                         'layers %d' % len(image.get_layers()),
                         'size %dx%d' % (image.get_width(), image.get_height()),
                         'unchanged %s' % ('yes' if checksum(image) == before else 'no')])
    # undo: the state after OK, then wait for the test's Ctrl+Z
    after = (image.get_width(), image.get_height(), len(image.get_layers()), checksum(image))
    now = after
    t = time.time()
    while (now == after and not os.path.exists(os.path.join(out, 'undone')) and
           time.time() - t < 300):
        time.sleep(0.5)
        now = (image.get_width(), image.get_height(), len(image.get_layers()), checksum(image))
    write('undo.txt', ['changed %s' % ('no' if now == after else 'yes'),
                       'size %dx%d' % (now[0], now[1]),
                       'layers %d' % now[2],
                       'pixels %s' % ('same' if now[3] == before else 'different'),
                       'dirty %s' % ('yes' if image.is_dirty() else 'no')])

wait('done')
quit_proc = pdb.lookup_procedure('gimp-quit')
qc = quit_proc.create_config()
qc.set_property('force', True)
quit_proc.run(qc)
