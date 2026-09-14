"""SI-first unit parsing and conversion built on Pint.

All user-facing engineering inputs (for example ``"40 mm"``, ``"205 W/(m*K)"``,
``"25 degC"``, ``"0.2 K/W"``) are parsed into Pint quantities and converted to
the canonical SI units used everywhere else in the workflow.

Canonical internal SI units:

- length: ``m``
- absolute temperature: ``K``
- temperature difference: ``K``
- power: ``W``
- thermal conductivity: ``W/(m*K)``
- volumetric heat generation: ``W/m**3``
- surface heat flux: ``W/m**2``
- convection/contact conductance: ``W/(m**2*K)``
- thermal resistance: ``K/W``
- area-normalized resistance: ``m**2*K/W``
"""

from __future__ import annotations

import functools
import re
from typing import Union

import pint


_LEADING_NUMBER = re.compile(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*(.*)$")


SI_LENGTH = "meter"
SI_AREA = "meter ** 2"
SI_VOLUME = "meter ** 3"
SI_TEMPERATURE = "kelvin"
SI_POWER = "watt"
SI_THERMAL_CONDUCTIVITY = "watt / (meter * kelvin)"
SI_VOLUMETRIC_SOURCE = "watt / meter ** 3"
SI_SURFACE_FLUX = "watt / meter ** 2"
SI_CONDUCTANCE = "watt / (meter ** 2 * kelvin)"
SI_RESISTANCE = "kelvin / watt"
SI_AREA_RESISTANCE = "meter ** 2 * kelvin / watt"


class UnitError(ValueError):
    """Raised when a value cannot be parsed or has the wrong dimensionality."""


@functools.lru_cache(maxsize=1)
def unit_registry() -> pint.UnitRegistry:
    """Return the process-wide Pint unit registry.

    A single shared registry is required so that quantities remain comparable.
    """

    registry = pint.UnitRegistry()
    try:
        registry.formatter.default_format = "~P"
    except AttributeError:  # older Pint releases
        registry.default_format = "~P"
    return registry


Quantity = pint.Quantity
QuantityInput = Union[str, pint.Quantity]


def parse_quantity(value: QuantityInput) -> pint.Quantity:
    """Parse a string or quantity into a Pint quantity on the shared registry.

    A leading numeric magnitude is separated from the unit expression so that
    offset units such as ``degC`` are constructed unambiguously (Pint cannot
    evaluate ``"25 degC"`` as a multiplication expression).
    """

    registry = unit_registry()
    if isinstance(value, registry.Quantity):
        return value
    if not isinstance(value, str):
        raise UnitError(f"unsupported quantity input type: {type(value)!r}")

    match = _LEADING_NUMBER.match(value)
    try:
        if match is not None:
            magnitude = float(match.group(1))
            unit_text = match.group(2).strip()
            if unit_text:
                return registry.Quantity(magnitude, unit_text)
            return registry.Quantity(magnitude)
        return registry.Quantity(value)
    except (pint.errors.UndefinedUnitError, pint.errors.DimensionalityError) as exc:
        raise UnitError(f"could not parse quantity {value!r}: {exc}") from exc
    except Exception as exc:  # pint raises assorted parser errors
        raise UnitError(f"could not parse quantity {value!r}: {exc}") from exc


def _convert(value: QuantityInput, target: str, description: str) -> float:
    """Convert a quantity to the target unit and return its magnitude."""

    quantity = parse_quantity(value)
    try:
        converted = quantity.to(target)
    except pint.errors.DimensionalityError as exc:
        raise UnitError(
            f"{description}: {value!r} is not convertible to {target}: {exc}"
        ) from exc
    return float(converted.magnitude)


def length_to_m(value: QuantityInput) -> float:
    """Convert a length to meters."""

    return _convert(value, SI_LENGTH, "length")


def area_to_m2(value: QuantityInput) -> float:
    """Convert an area to square meters."""

    return _convert(value, SI_AREA, "area")


def volume_to_m3(value: QuantityInput) -> float:
    """Convert a volume to cubic meters."""

    return _convert(value, SI_VOLUME, "volume")


def power_to_w(value: QuantityInput) -> float:
    """Convert a power to watts."""

    return _convert(value, SI_POWER, "power")


def conductivity_to_si(value: QuantityInput) -> float:
    """Convert a thermal conductivity to W/(m*K)."""

    return _convert(value, SI_THERMAL_CONDUCTIVITY, "thermal conductivity")


def volumetric_source_to_si(value: QuantityInput) -> float:
    """Convert a volumetric heat generation to W/m**3."""

    return _convert(value, SI_VOLUMETRIC_SOURCE, "volumetric heat generation")


def surface_flux_to_si(value: QuantityInput) -> float:
    """Convert a surface heat flux to W/m**2."""

    return _convert(value, SI_SURFACE_FLUX, "surface heat flux")


def conductance_to_si(value: QuantityInput) -> float:
    """Convert a convection/contact conductance to W/(m**2*K)."""

    return _convert(value, SI_CONDUCTANCE, "conductance")


def resistance_to_si(value: QuantityInput) -> float:
    """Convert a total thermal resistance to K/W."""

    return _convert(value, SI_RESISTANCE, "thermal resistance")


def area_resistance_to_si(value: QuantityInput) -> float:
    """Convert an area-normalized resistance to m**2*K/W."""

    return _convert(value, SI_AREA_RESISTANCE, "area-normalized resistance")


def absolute_temperature_to_kelvin(value: QuantityInput) -> float:
    """Convert an absolute temperature (e.g. ``25 degC``) to kelvin.

    Offset units are handled correctly: ``25 degC`` becomes ``298.15 K``.
    """

    quantity = parse_quantity(value)
    try:
        converted = quantity.to(SI_TEMPERATURE)
    except pint.errors.DimensionalityError as exc:
        raise UnitError(
            f"absolute temperature: {value!r} is not a temperature: {exc}"
        ) from exc
    return float(converted.magnitude)


def temperature_difference_to_kelvin(value: QuantityInput) -> float:
    """Convert a temperature difference to kelvin.

    A kelvin difference and a degree-Celsius difference are numerically equal,
    so both are accepted. Offset absolute-temperature units are rejected to
    avoid silently treating an absolute temperature as a difference.
    """

    registry = unit_registry()
    quantity = parse_quantity(value)
    if quantity.units == registry.degC:
        return float(quantity.magnitude)
    try:
        converted = quantity.to(SI_TEMPERATURE)
    except pint.errors.DimensionalityError as exc:
        raise UnitError(
            f"temperature difference: {value!r} is not a temperature: {exc}"
        ) from exc
    return float(converted.magnitude)
