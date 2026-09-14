"""IC-package material registry.

Each material is a dict with PBR-ish fields used by FreeCAD 1.1's
``App::PropertyMaterial`` (legacy 6-tuple) AND the new
``App::PropertyMaterialList`` / ``ShapeAppearance`` system.

Until the headless writer can emit ``App::PropertyMaterialList`` reliably,
we serialise materials as ``App::PropertyMaterial`` (legacy 6-tuple) inside
GuiDocument.xml via :func:`fcstd_visibility.apply_default_visibility`. The
GUI will upgrade it on first save.

Color tuples are RGB floats in [0..1]. ``shininess`` is in [0..1] (0=matte,
1=mirror). ``transparency`` is in [0..1] (0=opaque).

Usage::

    from materials import MATERIALS
    apply_default_visibility(
        doc, output_path,
        materials={
            "Substrate":     MATERIALS["solder_mask_green"],
            "StiffenerRing": MATERIALS["nickel_steel"],
            "SiliconDie":    MATERIALS["silicon_die"],
            "BgaBalls":      MATERIALS["sac305_solder"],
        },
    )

If a builder needs to tweak a stock material it should make a copy via
:func:`tweak`, NOT mutate the registry.
"""

from __future__ import annotations

from typing import Tuple, Dict, Optional

Color = Tuple[float, float, float]


class Material:
    """One named PBR-ish material.

    Stored as the FreeCAD legacy 6-tuple shape because it serialises to a
    single XML element with no auxiliary blob files. FreeCAD 1.1 still
    accepts and upgrades this form to the new ShapeAppearance.
    """

    __slots__ = (
        "name", "ambient", "diffuse", "specular",
        "emissive", "shininess", "transparency", "metallic",
        "anisotropic", "brushed", "textured", "texture_set", "worn",
    )

    def __init__(
        self,
        name: str,
        diffuse: Color,
        *,
        ambient: Optional[Color] = None,
        specular: Color = (0.10, 0.10, 0.10),
        emissive: Color = (0.0, 0.0, 0.0),
        shininess: float = 0.20,
        transparency: float = 0.0,
        metallic: float = 0.0,
        anisotropic: float = 0.0,
        brushed: bool = False,
        textured: bool = False,
        texture_set: Optional[str] = None,
        worn: bool = False,
    ):
        self.name = name
        # If ambient not supplied, derive a darker variant of diffuse.
        if ambient is None:
            ambient = tuple(c * 0.25 for c in diffuse)  # type: ignore[assignment]
        self.ambient = ambient
        self.diffuse = diffuse
        self.specular = specular
        self.emissive = emissive
        self.shininess = float(shininess)
        self.transparency = float(transparency)
        # ``metallic`` is NOT used by FreeCAD's legacy ``App::PropertyMaterial``
        # (it has no metalness channel) -- it exists purely so external PBR
        # renderers (e.g. the Blender bridge, ``blender_render.py``) can map
        # the material onto a Principled BSDF correctly. Metals reflect their
        # environment; dielectrics don't. Keep it in [0..1].
        self.metallic = float(metallic)
        # ``anisotropic`` / ``brushed`` are likewise Blender-only hints: the
        # former stretches the Principled-BSDF specular highlight, the latter
        # turns on a fine lengthwise grain bump (see
        # ``blender_render_job._add_brushed_grain``) so brushed-metal finishes
        # read as brushed rather than flat satin. Ignored by FreeCAD.
        self.anisotropic = float(anisotropic)
        self.brushed = bool(brushed)
        # ``textured`` adds a fine ISOTROPIC micro-bump in the Blender bridge
        # (see ``blender_render_job._add_plastic_grain``) so reflective molded
        # plastic (e.g. DDR sockets/connectors) reads as real plastic, not a
        # perfect CG mirror. Ignored by FreeCAD.
        self.textured = bool(textured)
        # ``texture_set`` = name of a PBR texture folder under
        # ``projects/_textures/<name>/`` (BaseColor/Roughness/Normal/
        # Displacement). The Blender bridge box-projects it onto the part
        # (tinted by ``diffuse``) for a real molded-plastic/PCB surface.
        # ``worn`` = etched/faded marking (silkscreen) -- a noise mask breaks
        # the text up so it reads laser-marked, not a crisp white decal.
        # Both Blender-only; ignored by FreeCAD.
        self.texture_set = texture_set
        self.worn = bool(worn)

    # Convenience accessors used by the visibility writer
    @property
    def color(self) -> Color:
        """Shortcut for the diffuse color (used as ShapeColor fallback)."""
        return self.diffuse

    def as_property_material_tuple(self) -> Tuple[Color, Color, Color, Color, float, float]:
        """Return the (ambient, diffuse, specular, emissive, shininess,
        transparency) tuple in the order expected by FreeCAD's
        ``App::PropertyMaterial`` serialiser."""
        return (
            self.ambient, self.diffuse, self.specular,
            self.emissive, self.shininess, self.transparency,
        )

    def tweak(self, **overrides) -> "Material":
        """Return a shallow copy with selected fields overridden."""
        kw = dict(
            ambient=self.ambient, specular=self.specular,
            emissive=self.emissive, shininess=self.shininess,
            transparency=self.transparency, metallic=self.metallic,
            anisotropic=self.anisotropic, brushed=self.brushed,
            textured=self.textured, texture_set=self.texture_set,
            worn=self.worn,
        )
        kw.update(overrides)
        return Material(
            overrides.get("name", self.name),
            overrides.get("diffuse", self.diffuse),
            **{k: v for k, v in kw.items() if k not in ("name", "diffuse")},
        )

    def as_pbr(self) -> Dict[str, object]:
        """Return Blender-Principled-BSDF-ready PBR parameters.

        Maps the legacy (diffuse, specular, shininess, transparency,
        metallic) appearance onto the inputs a physically-based renderer
        wants. ``roughness`` is derived from ``shininess`` (gloss) with a
        mild floor so even "mirror" materials keep a believable micro-
        roughness. Consumed by ``blender_render.py``.
        """
        roughness = max(0.04, min(1.0, 1.0 - self.shininess))
        return {
            "base_color": [self.diffuse[0], self.diffuse[1], self.diffuse[2]],
            "metallic": float(self.metallic),
            "roughness": float(roughness),
            "transmission": float(self.transparency),
            "anisotropic": float(self.anisotropic),
            "brushed": bool(self.brushed),
            "textured": bool(self.textured),
            "texture_set": self.texture_set,
            "worn": bool(self.worn),
        }


# ----------------------------------------------------------------------
#  Registry — IC packaging materials
# ----------------------------------------------------------------------
# Colors picked to match the legacy palette in build_vsvj1760.py /
# build_mi350.py so existing renders stay recognisable, then enhanced with
# physically-plausible specular + shininess.
MATERIALS: Dict[str, Material] = {
    # Organic substrate with green solder-mask. Slightly glossy, no metal.
    "solder_mask_green": Material(
        "Solder Mask Green",
        diffuse=(0.20, 0.45, 0.20),
        specular=(0.18, 0.20, 0.18),
        shininess=0.35,
    ),
    # Nickel-plated steel stiffener -- bright, low color, high specular.
    "nickel_steel": Material(
        "Nickel-Plated Steel",
        diffuse=(0.72, 0.72, 0.74),
        specular=(0.85, 0.85, 0.88),
        shininess=0.85,
        metallic=1.0,
    ),
    # Bare polished silicon die top -- very dark, slightly metallic.
    "silicon_die": Material(
        "Polished Silicon",
        diffuse=(0.18, 0.18, 0.22),
        specular=(0.45, 0.45, 0.50),
        shininess=0.75,
        metallic=0.5,
    ),
    # Logo recess: same silicon but matte (laser-etched roughness).
    "silicon_etched": Material(
        "Etched Silicon",
        diffuse=(0.08, 0.08, 0.10),
        specular=(0.05, 0.05, 0.05),
        shininess=0.05,
    ),
    # Exposed silicon die on a big lidless GPU/accelerator package (MI350 XCDs /
    # IOD, VSVJ1760 die). Real bare dies read as a VERY DARK grey, not the light
    # grey a reflective `silicon_die` shows under a bright studio. Low metallic +
    # modest gloss so it stays dark instead of mirroring the rig to light grey.
    "gpu_silicon_dark": Material(
        "GPU Bare Silicon (dark grey)",
        diffuse=(0.070, 0.070, 0.078),
        specular=(0.16, 0.16, 0.17),
        shininess=0.42,
        metallic=0.2,
    ),
    # Organic package SUBSTRATE on a big GPU/accelerator package. These are NOT
    # the consumer green solder-mask -- a high-layer-count flip-chip substrate
    # reads as a near-black dark charcoal (faint warm tint), with a low sheen.
    "gpu_substrate_dark": Material(
        "GPU Package Substrate (dark)",
        diffuse=(0.052, 0.049, 0.045),
        specular=(0.12, 0.12, 0.12),
        shininess=0.32,
    ),
    "mlcc_ceramic": Material(
        "MLCC Ceramic",
        diffuse=(0.45, 0.32, 0.20),
        specular=(0.10, 0.08, 0.06),
        shininess=0.25,
    ),
    # SAC305 lead-free solder ball -- tarnished gold/silver mix.
    "sac305_solder": Material(
        "SAC305 Solder",
        diffuse=(0.80, 0.78, 0.55),
        specular=(0.75, 0.72, 0.55),
        shininess=0.60,
        metallic=1.0,
    ),
    # Copper exposed pad (substrate-side traces / thermal pad accents).
    "copper": Material(
        "Bare Copper",
        diffuse=(0.72, 0.45, 0.20),
        specular=(0.85, 0.55, 0.30),
        shininess=0.70,
        metallic=1.0,
    ),
    # Tantalum/polymer bulk capacitor body -- dark orange/brown.
    "tantalum_polymer": Material(
        "Tantalum Polymer",
        diffuse=(0.55, 0.32, 0.10),
        specular=(0.15, 0.10, 0.06),
        shininess=0.30,
    ),
    # Black molded epoxy used for QFN/QFP/SOIC IC packages.
    "ic_epoxy_black": Material(
        "IC Epoxy Black",
        # Real molded IC epoxy: near-black with a fine dry-blasted matte
        # texture. The texture_set box-projects a real molded-plastic surface
        # (BaseColor tinted to this dark diffuse) so it stops reading as a
        # flat CG box. Slightly rougher than before (real epoxy is matte).
        diffuse=(0.045, 0.045, 0.050),
        specular=(0.13, 0.13, 0.14),
        shininess=0.32,
        texture_set="PlasticMoldDryBlast_7495",
    ),
    # Tin-plated lead frame / solder pad (slightly duller than SAC305).
    "tin_lead": Material(
        "Tin/Lead Pad",
        diffuse=(0.78, 0.78, 0.80),
        specular=(0.55, 0.55, 0.58),
        shininess=0.55,
        metallic=1.0,
    ),
    # FR-4 PCB substrate (green solder-mask top, no metal accents).
    "pcb_solder_mask": Material(
        "PCB Solder Mask",
        diffuse=(0.06, 0.32, 0.10),
        specular=(0.20, 0.25, 0.20),
        shininess=0.45,
    ),
    # Ferrite-core shielded inductor body -- very dark grey, slightly
    # glossy plastic coating over the magnetic powder.
    "inductor_ferrite": Material(
        "Shielded Inductor",
        diffuse=(0.10, 0.10, 0.11),
        specular=(0.18, 0.18, 0.20),
        shininess=0.30,
    ),
    # ENIG gold-plated PCIe edge connector fingers. Real PCIe contacts
    # are ~30 um Au flash over ~5 um Ni; the visual is a bright
    # warm yellow with strong specular and high gloss.
    "gold_plating": Material(
        "ENIG Gold",
        diffuse=(0.95, 0.78, 0.30),
        specular=(0.95, 0.85, 0.45),
        shininess=0.85,
        metallic=1.0,
    ),
    # Matte nickel for the PCIe-faceplate screws: "same material as the
    # faceplate but less shiny / more matte" (the user). Same nickel hue as
    # ``nickel_steel`` but a much lower gloss so the small screw heads read as
    # satin fasteners, not mirrors.
    "nickel_matte": Material(
        "Matte Nickel (faceplate screws)",
        diffuse=(0.70, 0.70, 0.72),
        specular=(0.45, 0.45, 0.48),
        shininess=0.38,
        metallic=1.0,
    ),
    # Nickel-plated stamped steel cage (OSFP / QSFP / SFP RF cages).
    # Slightly darker / cooler than the substrate stiffener-ring nickel
    # because cages are typically plated steel with a brushed finish.
    "cage_nickel": Material(
        "Nickel-plated Cage Steel",
        diffuse=(0.62, 0.62, 0.65),
        specular=(0.70, 0.70, 0.75),
        shininess=0.55,
        metallic=1.0,
    ),
    # Anodized aluminum extrusion (OSFP / QSFP transceiver housing).
    # Cooler grey with a satin specular -- distinct from the cage so
    # the user can tell the transceiver apart from the cage at a glance.
    "anodized_aluminum": Material(
        "Anodized Aluminum (transceiver housing)",
        diffuse=(0.48, 0.50, 0.55),
        specular=(0.55, 0.58, 0.62),
        shininess=0.35,
        metallic=0.8,
    ),
    # White printed product label (DDR5 RDIMM Samsung-style sticker,
    # also used for any white silkscreen-heavy area). Slight off-white
    # to avoid pure-white CG look; very matte (paper-like).
    "white_label": Material(
        "White Product Label",
        diffuse=(0.95, 0.94, 0.92),
        specular=(0.05, 0.05, 0.05),
        shininess=0.05,
    ),
    # DDR5 DRAM FBGA epoxy body. Slightly browner / warmer than the
    # generic `ic_epoxy_black` so a DRAM cluster reads visually
    # distinct from the centre RCD on a populated DIMM.
    "dram_black": Material(
        "DDR5 DRAM Epoxy",
        # Black molded epoxy, semi-gloss: "rough but reflective". Was a brown,
        # matte tone (0.10/0.09/0.08, shininess 0.25) that read grey/tan; now a
        # near-black body with moderate sheen so a DRAM cluster reads as dark
        # glossy plastic.
        diffuse=(0.018, 0.018, 0.020),
        specular=(0.22, 0.22, 0.23),
        shininess=0.55,
    ),
    # DDR5 RDIMM solder mask: DARK green (server RDIMM), with solder-mask sheen.
    # Distinct from the bright consumer `solder_mask_green` and the board's
    # `pcb_black` -- a recognizable green PCB without being garish.
    "pcb_green_dark": Material(
        "DDR5 Dark Green Solder Mask",
        diffuse=(0.018, 0.075, 0.035),
        specular=(0.20, 0.22, 0.20),
        shininess=0.50,
    ),
    # DDR5 socket / connector body: REFLECTIVE black injection-molded plastic
    # WITH a fine molded-plastic micro-texture (`textured` -> isotropic bump in
    # the Blender bridge) so it reads as real glossy plastic -- not a mirror,
    # and not the dead-matte `matte_black` screw finish it had before.
    "socket_black_plastic": Material(
        "Black Molded Plastic (textured)",
        diffuse=(0.016, 0.016, 0.019),
        specular=(0.45, 0.45, 0.47),
        shininess=0.66,        # reflective (roughness ~0.34)
        textured=True,
    ),
    # Laser/ink part-marking (silkscreen) on IC tops: off-white, matte.
    "silkscreen_white": Material(
        "Silkscreen (laser-etched)",
        # Real laser/ink IC marking is NOT a crisp bright-white decal: it's a
        # muted greyish off-white, semi-translucent, and unevenly etched (some
        # of each glyph is faded/ablated). `worn` drives a noise mask in the
        # bridge that fades portions of the text toward the body colour, and a
        # mild transparency softens it. Matte.
        diffuse=(0.46, 0.46, 0.45),
        specular=(0.06, 0.06, 0.06),
        shininess=0.06,
        transparency=0.18,
        worn=True,
    ),

    # ----- GPU enclosure / shroud finishes (Oriole HyperCard, MI350P-style) -----
    # Black PCB solder mask. High-layer-count server / accelerator boards
    # (e.g. AMD MI350P) use a near-black mask rather than the consumer
    # green. Very dark with a faint solder-mask gloss.
    "pcb_black": Material(
        "Black PCB Solder Mask",
        diffuse=(0.022, 0.022, 0.026),
        specular=(0.16, 0.16, 0.17),
        shininess=0.38,
    ),
    # Brushed black anodized aluminium GPU shroud / cover. Authored as a
    # TRUE black metal (the "black brushed metal" recipe: dark charcoal base
    # + Metallic 1.0) so the lengthwise brush lines read as alternating
    # glossy/dull metal streaks rather than flat satin paint. The Blender
    # bridge maps ``brushed=True`` to a heavily-stretched lengthwise Noise ->
    # ColorRamp roughness streaks + a subtle directional Bump
    # (``_add_brushed_grain``) and uses ``anisotropic`` (now full) to smear
    # the specular highlight along the brush axis.
    "brushed_black_aluminum": Material(
        "Brushed Black Anodized Aluminum",
        diffuse=(0.030, 0.030, 0.034),
        specular=(0.42, 0.42, 0.44),
        shininess=0.62,        # base gloss; brushed grain modulates around it
        metallic=1.0,          # true metal finish (per the brushed-metal recipe)
        anisotropic=1.0,       # full directional highlight along the brush axis
        brushed=True,
    ),
    # Brushed GUNMETAL anodized aluminium -- the MI350P hero-shot cover tone.
    # ``brushed_black_aluminum`` (base ~0.03) is a near-BLACK metal: under any
    # sane studio it just mirrors the (dim) surroundings and reads as a flat
    # black slab -- the exact "completely flat cover" problem. Real AMD Instinct
    # shrouds are a medium-dark gunmetal: a metal whose base colour is light
    # enough (~0.18) that, lit by a bright environment, it reads as a luminous
    # brushed grey with an obvious bright->dark sheen sweep, not black. Same
    # brushed recipe (anisotropic + lengthwise grain), just a usable base tone.
    "brushed_gunmetal": Material(
        "Brushed Gunmetal Aluminum",
        diffuse=(0.175, 0.180, 0.195),   # medium-dark; the metal tints the reflection
        specular=(0.55, 0.55, 0.58),
        shininess=0.58,        # base gloss; brushed grain modulates around it
        metallic=1.0,          # true metal finish
        anisotropic=1.0,       # full directional highlight along the brush axis
        brushed=True,
    ),
    # BLACK brushed-metal HERO cover (the user's spec: black top cover whose
    # LINEAR brush streaks must CATCH the light). The trap with a true-black
    # metal (``brushed_black_aluminum``, base 0.03) is that a metal reflects
    # base_color * environment -- at 3% there is nothing for the streaks to
    # reflect, so it stays a flat black slab. Real "black" anodized shrouds are
    # a dark ANTHRACITE (~0.10-0.12): still reads black, but reflective enough
    # that the bright studio reflector glints off the low-roughness brush bands
    # as visible lengthwise streaks. Glossier base + full anisotropy + the
    # lengthwise grain (``_add_brushed_grain``) make those streaks sharp.
    "brushed_black_hero": Material(
        "Brushed Black Hero Cover",
        # BASELINE PERFECT-BLACK SHINY metal: a true-black base (a metal tints
        # its reflection, so ~0.04 reads black even under a bright studio) with a
        # LOW roughness so it is a glossy black mirror. The brushed look does NOT
        # come from roughness streaks (that reads as dull grey + darker lines --
        # rejected); it comes from a BUMP (_add_brushed_grain) that cuts fine
        # irregular INDENTATIONS into this shiny black, which catch the light as
        # bright wavy brush lines. So: shiny black mirror + glinting grooves.
        diffuse=(0.040, 0.040, 0.046),
        specular=(0.7, 0.7, 0.72),
        shininess=0.80,        # roughness ~0.20 -> brushed-satin black (was 0.91
                               # mirror; a perfect mirror cannot show brush grain)
        metallic=1.0,
        # Anisotropy stretches the specular highlight ALONG the pinned world-X
        # tangent (the brush axis), turning the studio sweep into a directional
        # brushed sheen. At 0.5 the brush was imperceptible on the near-mirror
        # black; 0.9 makes the lengthwise streak read while keeping it black.
        anisotropic=0.9,
        brushed=True,
    ),
    # Dead-matte black -- internal heat-sink anodize / blackbody parts that
    # are barely visible through the faceplate. No specular sheen.
    "matte_black": Material(
        "Matte Black",
        diffuse=(0.022, 0.022, 0.022),
        specular=(0.03, 0.03, 0.03),
        shininess=0.04,
    ),
    # Brushed silver aluminium accent -- the MI350P-style silver AMD
    # wordmark and the polished step/trim ring around the lid top.
    "brushed_silver": Material(
        "Brushed Silver Aluminum",
        diffuse=(0.80, 0.80, 0.83),
        specular=(0.92, 0.92, 0.95),
        shininess=0.62,
        metallic=1.0,
        anisotropic=0.4,
        brushed=True,
    ),
    # High-reflection POLISHED silver / chrome -- the mirror-bright accent the
    # user asked for on the lid's step-down contour AND the AMD Instinct
    # wordmark. metallic=1.0 + very high gloss (roughness ~0.08) so it throws
    # crisp specular reflections of the studio rig (reads as bright reflective
    # metal, not the satin of ``brushed_silver``). No brushed grain -- a
    # high-reflection accent should be a clean mirror, not streaked.
    "polished_silver": Material(
        "Polished Silver",
        diffuse=(0.92, 0.92, 0.95),
        specular=(0.98, 0.98, 1.00),
        shininess=0.92,
        metallic=1.0,
    ),
    # Bright POLISHED silver for the engraved/inlaid AMD Instinct wordmark.
    # The inlay sits nearly flush -- it rises to within ENGRAVE_LIP (0.10 mm)
    # of the lid top -- so its up-facing surface reflects the STUDIO
    # ENVIRONMENT (sky gradient + key/rim lights), NOT the dark recess walls.
    # That is why a FULL metallic finish now reads as bright shiny silver:
    # the earlier ``metallic=0.40`` was needed only for a DEEP-recessed mark
    # whose tiny metal face would mirror the dark pocket and go grey/black.
    # Now matched to the shiny sheet-metal faceplate / OSFP cages so the
    # wordmark gets the same crisp specular reflections the user expects:
    # metallic=1.0, high gloss. No brushed grain (a fine wordmark has no room
    # for a readable brush direction; the grain would just read as noise).
    "engraved_silver": Material(
        "Engraved Silver Inlay",
        diffuse=(0.90, 0.90, 0.93),
        specular=(0.96, 0.96, 0.98),
        shininess=0.85,
        metallic=1.0,
    ),
    # HIGH-REFLECTIVITY bright silver/chrome for the AMD wordmark + the silver
    # shelf/step-trim (the user's "high reflectivity silver/metal"). A LIGHT
    # base (0.95) is the key: a metal reflects base * environment, so a light
    # base reads bright silver, while a slightly-soft roughness (~0.18) spreads
    # the frontal softbox into an EVEN bright sheen across the whole mark rather
    # than a hard mirror that goes dark wherever it faces the dark behind-camera.
    "chrome_bright": Material(
        "Bright Chrome Silver",
        diffuse=(0.95, 0.95, 0.97),
        specular=(0.98, 0.98, 1.00),
        shininess=0.82,        # roughness ~0.18 -> bright, even, still reflective
        metallic=1.0,
    ),
    # Brand-orange (#f26436) inlay for the engraved OriolePRISM wordmark on
    # the silver lid shelf. A painted/anodized orange fill (NOT metal): a
    # saturated warm orange with a moderate gloss so it reads as a filled
    # nameplate colour against the bright silver shelf, not a mirror.
    # #f26436 = (242,100,54)/255 = (0.949, 0.392, 0.212).
    "engraved_orange": Material(
        "Engraved Orange Inlay",
        # DEEP burnt orange. Pushed darker again (the bright studio key + the
        # Standard view transform lift it), so "Oriole" stays a rich dark orange
        # on the black top rather than a bright safety-orange.
        diffuse=(0.205, 0.058, 0.013),   # deep burnt orange (~#341003)
        specular=(0.22, 0.14, 0.10),
        shininess=0.42,
        metallic=0.0,
    ),

    # ----- Hydrofoil surfboard finishes -----
    # Pre-preg carbon-fiber weave (mast, wings, fuselage on premium foils):
    # a near-black glossy laminate with a faint isotropic weave texture.
    "carbon_fiber": Material(
        "Carbon Fiber Laminate",
        diffuse=(0.045, 0.045, 0.052),
        specular=(0.38, 0.38, 0.42),
        shininess=0.66,
        metallic=0.10,
        textured=True,
    ),
    # Painted/epoxy foilboard deck -- bright off-white gloss topcoat.
    "board_deck_white": Material(
        "Foilboard Deck (white epoxy)",
        diffuse=(0.90, 0.91, 0.93),
        specular=(0.34, 0.34, 0.36),
        shininess=0.52,
    ),
    # EVA / foam traction pad -- dark grey, dead-matte, fine micro-texture.
    "eva_traction_pad": Material(
        "EVA Traction Pad",
        diffuse=(0.10, 0.10, 0.11),
        specular=(0.05, 0.05, 0.05),
        shininess=0.08,
        textured=True,
    ),
    # Anodized-aluminium fuselage (the alt to a carbon pod) -- cool satin grey.
    "aluminum_fuselage": Material(
        "Anodized Aluminum Fuselage",
        diffuse=(0.40, 0.42, 0.46),
        specular=(0.62, 0.64, 0.68),
        shininess=0.55,
        metallic=1.0,
    ),
    # A2/A4 stainless socket-head fasteners -- bright satin steel.
    "stainless_steel": Material(
        "Stainless Steel Fastener",
        diffuse=(0.62, 0.63, 0.65),
        specular=(0.80, 0.80, 0.83),
        shininess=0.72,
        metallic=1.0,
    ),
}


def get(name: str) -> Material:
    """Look up a material by registry key, raising KeyError with a list
    of valid names if missing."""
    try:
        return MATERIALS[name]
    except KeyError:
        raise KeyError(
            f"Unknown material {name!r}. Available: {sorted(MATERIALS)}"
        )

