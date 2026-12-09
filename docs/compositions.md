# Composed models

A composed model couples an electrophysiology (EP) model and a contraction model, which are
registry models of their own, through a glue file. gotranx 2.11 builds it from a recipe (its
`compose`), and the result is stored as an ordinary `.ode` version of a model of its own. It
runs through the site's simulation like any other model.

A composition is neither split nor calibrated:

- Its file is whole. The ways to split it for a tissue model are recorded beside it, as
  *splits*, and `odezoo registry check` tries each.
- Calibration belongs where the model is used, so a composition keeps the parts' parameters as
  they are.

## What is recorded

A version of a composed model has two tables in its `model.toml`. `composition` says how the
file was made, and `splits` says how to split it:

```toml
[versions.composition]
time_unit = "ms"
glue = "v1.glue.ode"
glue_sha256 = "90e2c5e93cc72d00ca6b44477f4e951dc2432d7c15cd1f97b04cbcc80078a3df"
gotranx = "2.11.0"            # the gotranx that composed the file
myokit = "1.39.2"             # the myokit that converted a CellML part; only with one

[[versions.composition.parts]]
name = "ep"
model = "torord_dyn_cl"
version = "github-11e463d"
time_unit = "ms"

[[versions.composition.parts]]
name = "land"
model = "land_2017"
version = "github-6e5a5aa"
time_unit = "s"
rename = { a = "a_land", h = "h_land", dLambda = "dLambda_land" }

[versions.splits.cai]
description = "Calcium crosses to mechanics, and troponin's flux back to EP."
inputs = ["cai"]
outputs = ["Ta", "J_TRPN"]
```

- `time_unit` is `ms` or `s`, the unit the composed file is written in.
- `glue` is the glue file, kept beside the composed file as `<version id>.glue.ode`, and
  `glue_sha256` its sha256, so that the glue cannot change once released.
- `gotranx` and `myokit` are the tools that wrote the file. They are lower bounds: the file
  composes again with these versions or later ones.
- Each part has a `name` in the glue file, the `model` and `version` it was taken from, its own
  `time_unit` and, optionally, `rename`s of names that would clash.
- A split has `inputs` and `outputs`, the arguments of gotranx's `ODE.split(name, inputs,
  outputs)`, and a `description` of what crosses. The `name` that `ODE.split` takes first is the
  new component the split carves out, any name not already a component, such as "mechanics";
  the check passes the split's own name.

The names of the splits belong to the composition, not to odezoo.

## Why two tables

A file's identity is its sha256, so only a version's `license`, `notes` and `splits` may change
once it is released. `composition` is frozen, as `file` and `sha256` are, because it says how the
bytes were made. `splits` may be corrected, or added later, without a new version: a split does
not choose the bytes, it says how to use them. Any `.ode` version kept in the registry may have
splits, since `odezoo registry check` tries them on the kept file.

## Reading one

From Python, `Version.composition` is a
`Composition(time_unit, glue, glue_sha256, gotranx, parts, myokit)`
of `Part(name, model, version, time_unit, rename)`, and `Version.splits` maps each split's name
to a `Split(inputs, outputs, description)`. `composition` is `None` for a version that was not
composed, and `splits` is empty for one with no splits (any kept `.ode` version may have them).
`odezoo info ID` shows them as the tables "Composition of" and "Splits of" the
version, and the model's page on the site as "How `v1` was composed" and "Splits of `v1`", with
the glue file inline and each part linked to its page.

## Splitting one in Python

The registry has what is needed to split a composed model, and gotranx reads the rest from the
file:

```python
import gotranx, odezoo

path = odezoo.get("torord_dyn_cl_land_2017", version="v1")
split = odezoo.model("torord_dyn_cl_land_2017").version("v1").splits["cai"]
ode = gotranx.load_ode(path).split("mechanics", split.inputs, split.outputs)
```

## Conventions for tissue models

These are documented, not checked: odezoo stays generic, and a tissue solver refuses a model that
lacks what it needs. A composition meant for a tissue model follows them:

- The glue defines `lmbda`, the fibre stretch (1 at rest), and `dLambda`, its rate (0 at rest,
  in 1/ms in a composition written in ms).
- The contraction model reads the sarcomere length as `SL = lmbda*SL0`, its rate as
  `dSL = 1000*dLambda*SL0` (µm/s), and the calcium as `Ca = 1000*<the EP model's calcium>`
  (mM to µM).

On the site a composition is simulated with the EP model's own stimulus, at a fixed sarcomere
length (`lmbda` 1, `dLambda` 0), and its figure shows the membrane voltage, the cytosolic
calcium and the active tension. The category that selects this is
`excitation_contraction_coupling`.

## Papers

`[paper]` is required for every model, except one whose every version has a `composition` or is
derived from one (such as the composition with its initial values at steady state). When
the glue takes its coupling from a paper, that paper is the model's `[paper]`, and the
description says what the glue follows and what it does not. Otherwise the page says that the
model is composed and links the parts, whose pages cite theirs. Either way the composition is
documented: the description is required, and the page shows the parts, the renames and the glue.

## Licences

The composed file contains the equations of both parts.

- The version's `license` must be one of its parts', normally the stricter. odezoo does not
  judge compatibility.
- A licence that needs its notice kept (MIT, BSD-2-Clause, BSD-3-Clause) puts the notice in the
  composition's `LICENSE` file, copied from that part's. Land's is MIT, so every composition of
  Land has one.

## Adding one

`odezoo registry add composition`, from a recipe file, composes the parts' copies, tries each
split and writes the version, with the glue's sha256 and the installed tools' versions.
`odezoo registry check` then applies the composition rules, requires the glue's recorded sha256,
and composes again when the installed gotranx (and myokit) are the recorded versions or later:

- with exactly the recorded versions, the composed file must have the recorded sha256;
- with later ones, it may differ only in its first line, which names gotranx's version; any other
  difference is a warning, since the parts and the glue are unchanged, and the recorded file
  stands;
- with earlier ones, it is not composed again, which is a warning.

[Adding a model](adding-a-model.md) has the command and the recipe.
