# SPDX-License-Identifier: GPL-3.0-or-later
"""Central Blender/Python support contract and T1 migration table.

Only exact canonical paths match in API_CHANGES. No prefix/regex inference or
automatic repair. Action migration needs an appropriate slot/channelbag; it is
not a path rename. Source commits are the upstream references cited by the
official release notes.
"""

SUPPORTED = frozenset({(5, 2), (5, 3)})
SUPPORTED_PYTHON = (3, 13)
SUPPORTED_LABEL = 'Blender 5.2 LTS and 5.3'


def version_pair(version, *, allow_list=False):
    """Return a validated (major, minor) integer pair, or None if invalid."""
    if not (isinstance(version, tuple) or (allow_list and type(version) is list)):
        return None
    if len(version) < 2:
        return None
    major, minor = version[0], version[1]
    if type(major) is not int or type(minor) is not int or major < 0 or minor < 0:
        return None
    return (major, minor)


def is_supported_blender(version, *, allow_list=False):
    """True only for explicitly supported Blender major.minor releases."""
    pair = version_pair(version, allow_list=allow_list)
    return pair in SUPPORTED if pair is not None else False


def is_supported_python(version, *, allow_list=False):
    """True only for the supported Python major.minor runtime."""
    pair = version_pair(version, allow_list=allow_list)
    return pair == SUPPORTED_PYTHON if pair is not None else False


def is_supported_runtime(blender_version, python_version, *, allow_list=False):
    """True when both Blender and Python versions satisfy the support contract."""
    return (is_supported_blender(blender_version, allow_list=allow_list)
            and is_supported_python(python_version, allow_list=allow_list))


_NOTES = 'https://developer.blender.org/docs/release_notes/5.0/python_api/'
API_CHANGES = {
    'bpy.types.Action.fcurves': {
        'since': '5.0', 'replacement': 'bpy.types.ActionChannelbag.fcurves',
        'hint': 'Use the channelbag for the appropriate Action slot; not a direct rename.',
        'source': _NOTES, 'source_commit': '1395abc502',
    },
    'bpy.types.Action.groups': {
        'since': '5.0', 'replacement': 'bpy.types.ActionChannelbag.groups',
        'hint': 'Use the channelbag for the appropriate Action slot; not a direct rename.',
        'source': _NOTES, 'source_commit': '1395abc502',
    },
    'bpy.types.Brush.sculpt_tool': {
        'since': '5.0', 'replacement': 'bpy.types.Brush.sculpt_brush_type',
        'hint': 'Brush type property renamed in Blender 5.0.',
        'source': _NOTES, 'source_commit': 'ab3c129dd9',
    },
}
