# -*- coding: utf-8 -*-
"""Загрузка STEP / IGES, выбор одного тела, габарит, объём, родные единицы файла."""
from __future__ import annotations

import re
from pathlib import Path

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.IGESControl import IGESControl_Reader
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS


class LoadError(RuntimeError):
    pass


def load_shape(path: str | Path):
    """STEP или IGES → TopoDS_Shape в мм (OCC сам приводит единицы к мм)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".step", ".stp"):
        reader = STEPControl_Reader()
    elif ext in (".iges", ".igs"):
        reader = IGESControl_Reader()
    else:
        raise LoadError(f"неизвестное расширение: {path.name}")
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise LoadError(f"файл не читается: {path.name}")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise LoadError(f"в файле нет геометрии: {path.name}")
    if ext in (".iges", ".igs") and not solids(shape):
        shape = _sew_to_solid(shape)
    return shape


def _sew_to_solid(shape):
    """IGES часто хранит несшитые поверхности: сшить и закрыть в тело."""
    sew = BRepBuilderAPI_Sewing(1e-3)
    sew.Add(shape)
    sew.Perform()
    sewn = sew.SewedShape()
    exp = TopExp_Explorer(sewn, TopAbs_SHELL)
    out = []
    while exp.More():
        mk = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(exp.Current()))
        if mk.IsDone():
            out.append(mk.Solid())
        exp.Next()
    if len(out) == 1:
        return out[0]
    return sewn


def solids(shape) -> list:
    out = []
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        out.append(TopoDS.Solid_s(exp.Current()))
        exp.Next()
    return out


def single_solid(shape):
    """Ровно одно тело положительного объёма, иначе LoadError."""
    ss = [s for s in solids(shape) if volume(s) > 1e-9]
    if len(ss) != 1:
        raise LoadError(f"тел в файле: {len(ss)}, нужно ровно одно")
    return ss[0]


def bbox(shape) -> tuple[float, float, float, float, float, float]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    return box.Get()


def volume(shape) -> float:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return abs(props.Mass())


def native_units(path: str | Path) -> str:
    """'inch' | 'mm' | 'other' по заголовку STEP. Деталь всё равно приходит в мм; это нужно,
    чтобы выбрать стандарт листа: у дюймовой детали круглые размеры только в дюймах."""
    path = Path(path)
    if path.suffix.lower() not in (".step", ".stp"):
        return "other"
    try:
        head = path.read_text(encoding="latin-1", errors="ignore")[:400_000].upper()
    except OSError:
        return "other"
    if re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", head):
        return "inch"
    if re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.\s*\)", head):
        return "mm"
    return "other"
