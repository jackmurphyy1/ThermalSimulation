"""Backward-compat shim: re-exports the parametric PCB component
library that now lives in the ``component_library/`` package.

New code should ``from component_library import COMPONENTS, build_placed,
make_mlcc, make_chip_resistor, make_dram_fbga, make_inductor_molded,
make_ic_block, make_polymer_bulk, beveled_box``. This module keeps the
old ``pcb_components`` import surface working so existing builders
(``build_gpu_hypercard.py``) don't need to change in lockstep with the
library refactor.

See AGENTS.md sections 2.5 and 16 (component library) for why every
new builder MUST reuse these factories instead of re-implementing the
same shape locally with raw ``Part.makeBox``.
"""

from component_library import (  # noqa: F401
    COMPONENTS, ComponentSpec, ComponentFactory,
    list_components, build_placed,
    beveled_box,
    make_mlcc, make_polymer_bulk,
    make_chip_resistor,
    make_ic_block,
    make_inductor_molded,
    make_dram_fbga,
)

