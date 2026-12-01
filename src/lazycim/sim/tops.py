"""The model dict of TOPS, the Tiny Open Power System Simulator.

TOPS (github.com/hallvar-h/TOPS) reads a dict of tables, each a list of rows
under a header row. This module fills it from the graph; the format is
described in the Simulator exporters page of the docs.

Options
-------
base_mva : float
    The system base, MVA. Default 1000.
f : float
    The nominal frequency, Hz. Default 50.
slack_bus : str | None
    The bus name to use as angle reference. Default: the bus of the in-service
    machine with the largest rated power.
load_model : str
    The TOPS model of every load, constant impedance ``"Z"`` by default.
converters : str
    What a ``PowerElectronicsConnection`` (a wind, solar or battery unit behind
    a converter) becomes. ``"vsc"`` (default) is a row of TOPS's ``VSC``, under
    ``model["vsc"]["VSC"]`` with its mRID in ``sim.ids["vsc"]``: it injects the
    ``p`` and ``q`` of the graph, as ``P_setp`` and ``Q_setp`` in MW and Mvar,
    through a current controller synchronised by a PLL. The graph has no
    attribute for the controller's ``T_pll``, ``T_i``, ``P_K_p``, ``P_K_i``,
    ``Q_K_p`` and ``Q_K_i``; they come from ``defaults`` under ``"VSC"``
    (``{"VSC": {"T_pll": 0.05}}``), over 0.1 s, 1 s and 0.1 for each gain.
    One the ``VSC`` has not is left out, with an
    :class:`~lazycim.sim.UnknownDefaultWarning`.
    ``"loads"`` makes each a row of ``loads`` instead, a negative load of the
    ``load_model``, which keeps the power balance and nothing of the dynamics.
defaults : str | dict | Callable[[str], dict] | list | None
    Parameters for what the graph has none for. A dict is by TOPS column (``H``,
    ``X_d``, ...) with a dict per controller model under its name
    (``{"IEEET1": {"T_r": 0.02}}``); a function returns one, called with the
    name of each machine and of each converter, so one that looks names up
    must expect both; a name, ``"kundur"`` or ``"ieee39"``, is the typical machine and
    controllers of that TOPS model. A list layers them, the later over the
    earlier. What the graph holds wins. A ``T_r`` of 0.02 s, the value of TOPS's
    own K2A test, is the lowest layer of all, since the CIM exciter has no
    attribute for it.
topology : str
    ``"node_breaker"`` (default) keeps every ConnectivityNode as a bus and
    every switch as a row of the ``Switch`` table, ``closed`` or not, named after
    the switch with its mRID in ``sim.ids["switches"]``. A line with no impedance,
    which TOPS cannot take as a branch, is one too. ``"bus_branch"`` merges the
    nodes that closed switches and such lines join, and exports no switch.
switch_admittance : float | complex
    The admittance of a closed switch, per unit on the system base. A positive
    number is a reactive admittance of that size, ``-1j * value``; a complex
    number is taken as it is. Default ``-1e4j``, a reactance of 1e-4. TOPS's own
    default is a conductance, which leaves the load flow of a grid with a chain
    of switches between its machines singular, whatever its size. The ``y`` of a
    ``Switch`` is a Python complex, so a model with switches is not JSON.
controllers : bool
    Export the governors, exciters and stabilizers of the graph, as ``gov``,
    ``avr`` and ``pss`` rows named after their machine, with their mRIDs in
    ``sim.ids``. Default ``True``. A class TOPS has no model for is an error.
    Parameters the graph lacks come from ``defaults``, under the TOPS model's
    name: ``{"IEEET1": {"T_r": 0.02}}``.
add_controllers : bool
    Give every machine the graph has no governor for a ``TGOV1``, and every one
    it has no exciter for a ``SEXS``, with the parameters of the preset in
    ``defaults``, which this needs. A machine with its own keeps it. They are
    rows named after the machine, with its mRID in ``sim.ids["gov"]`` and
    ``["avr"]`` and listed in ``sim.ids["added"]``, since the graph has no
    object for them. Default ``False``.
plls : bool | dict[str, float]
    Add a ``PLL1`` to every bus, named after it, to measure the frequency there.
    A dict overrides its parameters; the only one is ``T_filter``, the filter time
    constant in seconds (default 0.1). Default ``False``.
voltage_fallback : str | None
    What a machine with no ``RegulatingControl.targetValue`` regulates to.
    ``None`` (default) reports it as an error. ``"sv"`` takes the voltage the
    state variables hold at its terminal, else the nominal voltage of its bus.
    ``"nominal"`` takes the nominal voltage.
unreachable : str
    What becomes of the buses no branch in service joins to the slack bus, and
    of what is on them. ``"drop"`` (default) leaves them out of the model, which
    TOPS can then initialise: its load flow fails on a part cut off from the
    slack bus. A branch with one end there goes too, since TOPS has no row for
    half a branch, so bringing the part back adds rows, which a refresh reports
    as ``rebuilt``. ``"keep"`` keeps every row: cutting a part off or bringing
    it back is a ``connected`` or ``closed`` value that changed, as for any
    other branch, and the model is the grid as it is, islands included. Either
    way ``sim.ids["de_energised"]`` lists the buses cut off now;
    :func:`drop_unreachable` leaves them out of a kept model later.
    :class:`~lazycim.sim.tops_live.LiveTops` keeps them by default, and decides
    itself what of them it can build.

Equipment with terminals that none of the above reads, such as an
``ExternalNetworkInjection`` or a ``StaticVarCompensator``, has no row. It is
listed in ``sim.ids["not_exported"]``, by mRID with its class, and an
:class:`~lazycim.sim.UnexportedEquipmentWarning` names the classes. Busbar
sections, junctions and grounds carry no power of their own, and are not listed.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
import warnings
from collections import Counter, defaultdict
from typing import Any

import lazycim
from lazycim import F, L
from lazycim._typical_dynamics import IEEET1_T_R, PRESETS, Preset
from lazycim.sim.base import (
    Exporter,
    SimDelta,
    SimModel,
    UnexportedEquipmentWarning,
    UnknownDefaultWarning,
    diff_models,
    missing,
    register,
    unique_names,
)
from lazycim.sim.controllers import SPECS, read_controllers
from lazycim.sim.topology import (
    SWITCHES,
    connectivity_buses,
    reachable,
    switch_states,
    terminal_table,
)

#: Header of each table TOPS reads, in the order the rows are written.
_HEADERS = {
    "buses": ["name", "V_n"],
    "lines": ["name", "from_bus", "to_bus", "unit", "R", "X", "B", "connected"],
    "transformers": [
        "name",
        "from_bus",
        "to_bus",
        "S_n",
        "V_n_from",
        "V_n_to",
        "N_par",
        "R",
        "X",
        "ratio_from",
        "ratio_to",
        "connected",
    ],
    "loads": ["name", "bus", "P", "Q", "model"],
    "shunts": ["name", "bus", "V_n", "Q", "model"],
}

#: The columns of a TOPS ``GEN`` after its operating point, with the CIM
#: ``SynchronousMachineTimeConstantReactance`` attribute each comes from.
_DYNAMICS = {
    "H": "inertia",
    "D": "damping",
    "X_d": "xDirectSync",
    "X_q": "xQuadSync",
    "X_d_t": "xDirectTrans",
    "X_q_t": "xQuadTrans",
    "X_d_st": "xDirectSubtrans",
    "X_q_st": "xQuadSubtrans",
    "T_d0_t": "tpdo",
    "T_q0_t": "tpqo",
    "T_d0_st": "tppdo",
    "T_q0_st": "tppqo",
}
_GEN_HEADER = ["name", "bus", "S_n", "V_n", "P", "V", *_DYNAMICS]


_TOPOLOGIES = ("node_breaker", "bus_branch")
_SWITCH_HEADER = ["name", "from_bus", "to_bus", "closed", "y"]
_SWITCH_ADMITTANCE = -1e4j

#: Options an earlier version took, each with what replaced it.
_REMOVED_OPTIONS = {
    "switches_as_branches": (
        'switches are Switch rows by default; topology="bus_branch" merges them'
    ),
    "open_switches": "an open switch is a Switch with closed=False",
    "open_impedance": "an open switch is a Switch with closed=False",
    "switch_impedance": "a closed switch has the admittance switch_admittance",
}
_VOLTAGE_FALLBACKS = (None, "sv", "nominal")
_UNREACHABLE = ("drop", "keep")
_CONVERTERS = ("vsc", "loads")
_PLL_DEFAULTS = {"T_filter": 0.1}

#: The columns of a TOPS ``VSC`` the graph has no attribute for, with the
#: values TOPS's users give them: a 0.1 s PLL, a 1 s current lag, and PI
#: controllers of power with gains of 0.1.
_VSC_DEFAULTS = {
    "T_pll": 0.1,
    "T_i": 1.0,
    "P_K_p": 0.1,
    "P_K_i": 0.1,
    "Q_K_p": 0.1,
    "Q_K_i": 0.1,
}
_VSC_HEADER = ["name", "bus", "P_setp", "Q_setp", *_VSC_DEFAULTS]

#: Where a warning skips to find the caller's line: out of lazycim.
_LAZYCIM = (os.path.dirname(lazycim.__file__),)

#: Equipment with terminals that carries no power of its own, so has no row.
_NO_ROW = (L.BusbarSections, L.Junctions, L.Grounds, L.GroundDisconnectors)


_missing = missing

#: The controller specs by the TOPS model they write.
_SPECS_BY_MODEL = {spec.model: spec for spec in SPECS.values()}

#: What every export starts from, under the layers the caller gives.
_BUILT_IN_DEFAULTS = {"IEEET1": {"T_r": IEEET1_T_R}, "VSC": _VSC_DEFAULTS}


def _merged(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """``over`` on ``base``; the parameters of a controller model merge by column."""
    merged = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


#: The columns that name a bus. A value that moves in one of them rewires the model.
_BUS_COLUMNS = {"bus", "from_bus", "to_bus"}

#: The components whose rows are branches, which ``ids["out_of_service"]`` lists.
_BRANCH_TABLES = ("lines", "transformers", "switches")

#: The component of ``SimModel.ids`` that a key of the model holds, where they differ.
_IDS_OF = {"pll": "plls"}


def drop_unreachable(model: dict[str, Any], dead: set[str]) -> dict[str, set[str]]:
    """Leave the buses ``dead`` out of a TOPS model, with every row on them.

    That is each branch with an end there, each load, shunt, machine and PLL
    there, and the controllers of the machines left out. A table of a model
    that is left with no row goes, as TOPS ignores it anyway, save the
    machines'. ``model`` is changed in place.

    Parameters
    ----------
    model : dict[str, Any]
        A TOPS model dict, as :class:`TopsExporter` writes it.
    dead : set[str]
        Names of buses, such as those of ``sim.ids["de_energised"]``.

    Returns
    -------
    dict[str, set[str]]
        The names of the rows left out, by the component of
        :attr:`~lazycim.sim.SimModel.ids` that lists them (``"buses"``,
        ``"lines"``, ``"plls"``, ``"gov"``, ...). Components that lost none are
        not there.
    """
    gone: dict[str, set[str]] = defaultdict(set)

    def keep(component: str, table: list[list[Any]], rows_out) -> list[list[Any]]:
        header, *rows = table
        kept = [header]
        for row in rows:
            if rows_out(dict(zip(header, row, strict=False))):
                gone[_IDS_OF.get(component, component)].add(row[0])
            else:
                kept.append(row)
        return kept

    def on_dead(values: dict[str, Any]) -> bool:
        return any(values.get(column) in dead for column in _BUS_COLUMNS)

    def tables(predicate) -> None:
        for component, value in list(model.items()):
            if component == "buses":
                continue
            if isinstance(value, list) and value and isinstance(value[0], list):
                model[component] = keep(component, value, predicate)
            elif isinstance(value, dict):
                for kind, table in list(value.items()):
                    if not (isinstance(table, list) and table):
                        continue
                    kept = keep(component, table, predicate)
                    if len(kept) > 1 or component == "generators":
                        value[kind] = kept
                    else:
                        del value[kind]
                if not value:
                    del model[component]

    if not dead:
        return {}
    model["buses"] = keep(
        "buses", model["buses"], lambda values: values["name"] in dead
    )
    tables(on_dead)
    machines = set(gone.get("generators", ()))
    if machines:
        tables(lambda values: values.get("gen") in machines)
    return dict(gone)


@register("tops")
class TopsExporter(Exporter):
    """Reads the graph into a TOPS model dict. See the module for the options."""

    def __init__(self, repo: Any, **options: Any):
        super().__init__(repo, **options)
        #: The class of each object that has no row, read once per object.
        self._class_of: dict[str, str] = {}

    def convert(self) -> SimModel:
        self.rows: dict[str, list[list[Any]]] = defaultdict(list)
        self.ids: dict[str, dict[str, str]] = {
            c: {}
            for c in (
                *_HEADERS,
                "generators",
                "vsc",
                "switches",
                "out_of_service",
                "de_energised",
                "added",
                "not_exported",
            )
        }
        self.used: set[str] = set()
        self.read: set[str] = set()
        self.slack: str | None = None
        self.controller_tables: dict[str, dict[str, list[list[Any]]]] = {}

        for option, instead in _REMOVED_OPTIONS.items():
            if option in self.options:
                raise ValueError(f"{option} was removed: {instead}")
        topology = self.options.get("topology", "node_breaker")
        if topology not in _TOPOLOGIES:
            raise ValueError(f"topology must be one of {_TOPOLOGIES}, not {topology!r}")
        self.node_breaker = topology == "node_breaker"
        self.layers = self._defaults_layers()
        if self.options.get("add_controllers"):
            if not self.options.get("controllers", True):
                raise ValueError("add_controllers needs controllers to be exported")
            if not any(isinstance(layer, Preset) for layer in self.layers):
                raise ValueError("add_controllers needs a preset in defaults")
        self.rated_s: dict[str, float] = {}
        self.switch_admittance = self._switch_admittance()
        if self.options.get("voltage_fallback") not in _VOLTAGE_FALLBACKS:
            raise ValueError(
                f"voltage_fallback must be one of {_VOLTAGE_FALLBACKS}, "
                f"not {self.options['voltage_fallback']!r}"
            )
        self.unreachable = self.options.get("unreachable", "drop")
        if self.unreachable not in _UNREACHABLE:
            raise ValueError(
                f"unreachable must be one of {_UNREACHABLE}, not {self.unreachable!r}"
            )
        self.converters_as = self.options.get("converters", "vsc")
        if self.converters_as not in _CONVERTERS:
            raise ValueError(
                f"converters must be one of {_CONVERTERS}, not {self.converters_as!r}"
            )
        plls = self.options.get("plls")
        pll = {**_PLL_DEFAULTS, **(plls if isinstance(plls, dict) else {})}
        if pll.keys() != _PLL_DEFAULTS.keys():
            unknown = sorted(pll.keys() - _PLL_DEFAULTS.keys())
            raise ValueError(f"plls has no parameter {', '.join(unknown)}")

        terminals = terminal_table(self.tables)
        buses = connectivity_buses(
            self.tables,
            terminals,
            switches=not self.node_breaker,
            zero_impedance_lines=not self.node_breaker,
        )
        self._index_buses(terminals, buses)
        self.lines()
        if self.node_breaker:
            self.switches()
        self.transformers()
        self.loads()
        self.shunts()
        self.generators()
        if self.converters_as == "vsc":
            self.converters()
        if self.options.get("controllers", True):
            self.controllers()
        self._not_exported(terminals)
        dead = self._unreachable()

        buses = sorted(self.used)
        self.rows["buses"] = [[name, self.kv[name]] for name in buses]
        self.ids["buses"] = {name: self.bus_id[name] for name in buses}
        if plls:
            self.rows["plls"] = [[name, pll["T_filter"], name] for name in buses]
            self.ids["plls"] = dict(self.ids["buses"])
        # The other way round: a node's mRID to its bus, since ids["buses"]
        # only names the node a bus is called after. A de-energised bus keeps
        # its nodes, so that a lookup can tell it from a node of no bus.
        self.ids["node_to_bus"] = {
            node: name for node, name in self.node_bus.items() if name in self.used
        }

        model = self._model()
        self.ids["de_energised"] = {name: self.bus_id[name] for name in sorted(dead)}
        if dead and self.unreachable == "drop":
            self._forget(drop_unreachable(model, dead))
        return SimModel(model, self.ids)

    def refresh(self, *, members: bool = False) -> SimDelta:
        """Bring the model up to date with what the cache policy has expired.

        Every table the last :meth:`build` read is a frame, and only the
        objects the policy has expired are read again: with none expired this
        costs no query. The model is then derived again from the tables, which
        costs none, and the difference is copied over the model in place.

        ``delta.rebuilt`` is set when rows came or went, or when any row's
        ``bus``, ``from_bus`` or ``to_bus`` changed, which a running simulation
        cannot absorb.

        Parameters
        ----------
        members : bool
            Also look for equipment the store gained or lost. Tables that read
            every instance of a class share one query; any other table adds
            one plan query of its own.
        """
        if self.sim is None:
            raise RuntimeError("call build() before refresh()")
        if not self.tables.refresh(members=members):
            return SimDelta()

        new = self._convert()
        delta = diff_models(self.sim, new)
        if delta.added or delta.removed:
            delta.rebuilt, delta.reason = True, "rows were added or removed"
        elif any(change.column in _BUS_COLUMNS for change in delta.changes):
            delta.rebuilt, delta.reason = True, "equipment moved to other buses"
        self._adopt(new)
        return delta

    # ----------------------------------------------------------------------
    # The graph, indexed
    # ----------------------------------------------------------------------

    def _index_buses(self, terminals, buses: dict[str, str]) -> None:
        """Name every bus, and find the bus of every terminal."""
        nodes = self.tables.query(L.ConnectivityNodes).to_dataframe(
            mRID=F.mRID,
            name=F.name,
            kv=F.ConnectivityNodeContainer.BaseVoltage.nominalVoltage,
        )
        info = {r.mRID: (r.name, r.kv) for r in nodes.itertuples()}
        ids = sorted(set(buses.values()))
        names = unique_names(ids, [info[bus][0] for bus in ids])
        self.kv = {names[bus]: info[bus][1] for bus in ids}
        self.bus_id = {names[bus]: bus for bus in ids}

        self.node_bus = {node: names[bus] for node, bus in buses.items()}
        self.at: dict[str, tuple[str, bool]] = {}
        self.ends: dict[str, list[str]] = defaultdict(list)
        for row in terminals.sort_values("sequence").itertuples():
            self.at[row.terminal] = (names[buses[row.node]], row.connected is not False)
            self.ends[row.equipment].append(row.terminal)

    def _buses(
        self, mrid: str, count: int = 2, *, require_connected: bool = True
    ) -> list[str] | None:
        """The buses of an equipment's terminals.

        ``None`` when the equipment has not ``count`` terminals, which is
        reported, or, unless ``require_connected`` is false, when one of them is
        disconnected: loads, shunts and machines are left out then, where a
        branch is kept out of service.
        """
        terminals = self.ends.get(mrid, [])
        if len(terminals) != count:
            self.fail(mrid, f"has {len(terminals)} terminals, expected {count}")
            return None
        if require_connected and not self._in_service(mrid):
            return None

        return [self.at[t][0] for t in terminals]

    def _defaults_layers(self) -> list[Preset | dict | Any]:
        """The ``defaults`` option as a list of layers: presets, dicts, functions."""
        value = self.options.get("defaults")
        layers = []
        for layer in value if isinstance(value, list | tuple) else [value]:
            if isinstance(layer, str):
                if layer not in PRESETS:
                    raise ValueError(
                        f"defaults names no preset {layer!r}, which are {tuple(PRESETS)}"
                    )
                layers.append(PRESETS[layer])
            elif layer is None or isinstance(layer, dict) or callable(layer):
                layers.append(layer or {})
            else:
                raise ValueError(
                    "defaults must be a preset name, a dict, a function or a list of them"
                )
        return layers

    def _defaults(self, name: str, rated_s: float) -> dict[str, Any]:
        """What the layers give a machine, or a controller named after it.

        The machine's columns and, by TOPS model, the controllers'.
        """
        merged = _BUILT_IN_DEFAULTS
        for layer in self.layers:
            if isinstance(layer, Preset):
                values = {**layer.machine(rated_s), **layer.controllers}
            else:
                values = layer(name) if callable(layer) else layer
            merged = _merged(merged, values)
        return merged

    def _switch_admittance(self) -> complex:
        """The admittance of a closed switch, from the option."""
        value = self.options.get("switch_admittance")
        if value is None:
            return _SWITCH_ADMITTANCE
        if isinstance(value, complex):
            if value == 0:
                raise ValueError("switch_admittance must not be zero")
            return value
        if not value > 0:
            raise ValueError("switch_admittance must be positive")
        return complex(0, -value)

    def _in_service(self, mrid: str) -> bool:
        """Whether every terminal of an equipment is connected."""
        return all(self.at[t][1] for t in self.ends.get(mrid, []))

    def _out_of_service(self, mrid: str, table: str) -> None:
        """Record an exported row that carries no current."""
        self.ids["out_of_service"][mrid] = table

    def _read(self, *tokens: Any, **columns: Any) -> list[tuple[Any, str]]:
        """Each object of the classes with the columns asked for, and its row name.

        Row names are distinct across the classes read together. Each class is
        read for its own objects only, not its subclasses: the classes read
        together may be a class and its subclasses, as the loads are.

        An object typed as more than one of the classes is read once: for a
        switch that is also a breaker, a second row would sit beside the first,
        and opening one would leave the other closed.
        """
        found = {
            row.mRID: row
            for token in tokens
            for row in self.tables.query(token, polymorphic=False)
            .to_dataframe(mRID=F.mRID, name=F.name, **columns)
            .itertuples()
        }
        rows = list(found.values())
        self.read.update(found)
        names = unique_names([r.mRID for r in rows], [r.name for r in rows])

        return [(row, names[row.mRID]) for row in rows]

    def _add(self, component: str, mrid: str, name: str, *values: Any) -> None:
        self.rows[component].append([name, *values])
        self.ids[component][name] = mrid

    def _model(self) -> dict[str, Any]:
        model: dict[str, Any] = {
            "base_mva": self.options.get("base_mva", 1000),
            "f": self.options.get("f", 50),
            "slack_bus": self.slack,
        }
        for component, header in _HEADERS.items():
            model[component] = [header, *self.rows[component]]
        model["generators"] = {"GEN": [_GEN_HEADER, *self.rows["generators"]]}
        if self.rows["vsc"]:
            model["vsc"] = {"VSC": [_VSC_HEADER, *self.rows["vsc"]]}
        if self.rows["switches"]:
            # TOPS ignores a table that holds only its header, so leave it out.
            model["switches"] = {"Switch": [_SWITCH_HEADER, *self.rows["switches"]]}
        for group, models in self.controller_tables.items():
            model[group] = models
        if self.rows["plls"]:
            model["pll"] = {"PLL1": [["name", "T_filter", "bus"], *self.rows["plls"]]}

        return model

    # ----------------------------------------------------------------------
    # Components
    # ----------------------------------------------------------------------

    def lines(self) -> None:
        """ACLineSegments, in ohm and siemens over their whole length."""
        for row, name in self._read(L.ACLineSegments, r=F.r, x=F.x, bch=F.bch):
            if self.node_breaker and row.r == 0 and row.x == 0:
                self._line_as_switch(row.mRID, name)
                continue
            buses = self._buses(row.mRID, require_connected=False)
            if buses is None:
                continue
            in_service = self._in_service(row.mRID)
            no_impedance = row.r == 0 and row.x == 0
            # A line with no impedance is merged into its bus, where it
            # conducts, and is no branch where it does not.
            if buses[0] == buses[1] or no_impedance:
                if in_service and not no_impedance:
                    self.fail(row.mRID, "joins a bus to itself")
                continue
            if any(_missing(v) for v in (row.r, row.x, row.bch)):
                self.fail(row.mRID, "has no r, x or bch")
                continue
            self.used.update(buses)
            self._add(
                "lines",
                row.mRID,
                name,
                *buses,
                "Ohm",
                row.r,
                row.x,
                row.bch,
                in_service,
            )
            if not in_service:
                self._out_of_service(row.mRID, "lines")

    def switches(self) -> None:
        """Every switch with two terminals, as a row of the ``Switch`` table."""
        states = switch_states(self.tables)
        for row, name in self._read(*SWITCHES):
            ends = self.ends.get(row.mRID, [])
            if len(ends) == 2:
                self._add_switch(row.mRID, name, ends, is_open=states[row.mRID])

    def _line_as_switch(self, mrid: str, name: str) -> None:
        """A line with no impedance, closed while both its terminals are."""
        ends = self.ends.get(mrid, [])
        if len(ends) != 2:
            self.fail(mrid, f"has {len(ends)} terminals, expected 2")
            return
        self._add_switch(mrid, name, ends)

    def _add_switch(
        self, mrid: str, name: str, ends: list[str], *, is_open: bool = False
    ) -> None:
        """A ``Switch`` row between the buses of two terminals.

        It is closed unless the graph says it is open or a terminal is
        disconnected. Names are unique across lines and switches, so one that a
        line or another switch took gets a short mRID suffix.
        """
        (a, a_on), (b, b_on) = (self.at[t] for t in ends)
        if a == b:
            return
        if name in self.ids["lines"] or name in self.ids["switches"]:
            name = f"{name} [{mrid[:8]}]"
        closed = not is_open and a_on and b_on
        self.used.update((a, b))
        self._add("switches", mrid, name, a, b, closed, self.switch_admittance)
        if not closed:
            self._out_of_service(mrid, "switches")

    def transformers(self) -> None:
        """Two-winding PowerTransformers, per unit on the first winding.

        The ratio is that of the windings' rated voltages, tap changers
        included, against the nominal voltages of the buses they join.
        """
        windings = self.tables.query(L.PowerTransformerEnds).to_dataframe(
            mRID=F.mRID,
            transformer=F.PowerTransformer.mRID,
            number=F.endNumber,
            terminal=F.Terminal.mRID,
            r=F.r,
            x=F.x,
            rated_u=F.ratedU,
            rated_s=F.ratedS,
        )
        taps = self.tables.query(L.RatioTapChangers).to_dataframe(
            end=F.TransformerEnd.mRID,
            step=F.step,
            neutral_step=F.neutralStep,
            increment=F.stepVoltageIncrement,
            neutral_u=F.neutralU,
        )
        tap = {t.end: t for t in taps.itertuples()}
        by_transformer = defaultdict(list)
        for end in windings.itertuples():
            by_transformer[end.transformer].append(end)

        def rated(end) -> float:
            """The winding's voltage, moved off its rating by the tap position."""
            t = tap.get(end.mRID)
            if t is None or any(
                _missing(v) for v in (t.step, t.neutral_step, t.increment, t.neutral_u)
            ):
                return end.rated_u
            return t.neutral_u * (1 + (t.step - t.neutral_step) * t.increment / 100)

        for transformer, name in self._read(L.PowerTransformers):
            mrid = transformer.mRID
            ends = sorted(by_transformer.get(mrid, []), key=lambda e: e.number)
            if len(ends) != 2:
                self.fail(mrid, f"has {len(ends)} windings, only two are supported")
                continue
            buses = [self.at[e.terminal][0] for e in ends]
            in_service = all(self.at[e.terminal][1] for e in ends)
            first, second = ends
            if any(
                _missing(v) for v in (first.r, first.x, first.rated_u, first.rated_s)
            ):
                self.fail(mrid, "has no r, x, ratedU or ratedS on its first winding")
                continue
            ratio = (rated(second) / self.kv[buses[1]]) / (
                rated(first) / self.kv[buses[0]]
            )
            z_base = first.rated_u**2 / first.rated_s
            turns = (first.rated_u / second.rated_u) ** 2
            self.used.update(buses)
            self._add(
                "transformers",
                mrid,
                name,
                *buses,
                first.rated_s,
                first.rated_u,
                second.rated_u,
                1,
                (first.r + (second.r or 0) * turns) / z_base,
                (first.x + (second.x or 0) * turns) / z_base,
                ratio,
                1,
                in_service,
            )
            if not in_service:
                self._out_of_service(mrid, "transformers")

    def loads(self) -> None:
        """Loads, by the active and reactive power the graph says they draw.

        With ``converters="loads"``, the PowerElectronicsConnections too: they
        draw what they generate, negated, as the graph's sign says.
        """
        model = self.options.get("load_model", "Z")
        classes = [L.ConformLoads, L.NonConformLoads, L.EnergyConsumers]
        if self.converters_as == "loads":
            classes.append(L.PowerElectronicsConnections)
        for row, name in self._read(*classes, p=F.p, q=F.q):
            buses = self._buses(row.mRID, 1)
            if buses is None:
                continue
            if _missing(row.p) or _missing(row.q):
                self.fail(row.mRID, "has no p or q")
                continue
            self.used.update(buses)
            self._add("loads", row.mRID, name, buses[0], row.p, row.q, model)

    def shunts(self) -> None:
        """Linear shunt compensators, as Mvar at nominal voltage."""
        for row, name in self._read(
            L.LinearShuntCompensators, b=F.bPerSection, sections=F.sections
        ):
            buses = self._buses(row.mRID, 1)
            if buses is None:
                continue
            if _missing(row.b) or _missing(row.sections):
                self.fail(row.mRID, "has no bPerSection or sections")
                continue
            kv = self.kv[buses[0]]
            self.used.update(buses)
            q = row.b * row.sections * kv**2
            self._add("shunts", row.mRID, name, buses[0], kv, q, "Z")

    def _solved_voltages(self) -> dict[str, float]:
        """The kV the state variables hold at each equipment's terminal."""
        state = self.tables.query(L.SvVoltages).to_dataframe(
            node=F.TopologicalNode.mRID, v=F.v
        )
        solved = dict(zip(state.get("node", ()), state.get("v", ()), strict=True))
        terminals = self.tables.query(L.Terminals).to_dataframe(
            equipment=F.ConductingEquipment.mRID, node=F.TopologicalNode.mRID
        )
        return {
            equipment: solved[node]
            for equipment, node in zip(
                terminals.get("equipment", ()), terminals.get("node", ()), strict=True
            )
            # An unlinked terminal has no node, read back as an empty list.
            if isinstance(node, str) and solved.get(node, 0) > 0
        }

    def generators(self) -> None:
        """Synchronous machines, with the dynamics of the graph over the defaults."""
        columns = {column: getattr(F, attr) for column, attr in _DYNAMICS.items()}
        dynamics = {
            row.machine: row._asdict()
            for row in self.tables.query(L.SynchronousMachineTimeConstantReactances)
            .to_dataframe(machine=F.SynchronousMachine.mRID, **columns)
            .itertuples()
        }
        fallback = self.options.get("voltage_fallback")
        solved = self._solved_voltages() if fallback == "sv" else {}
        largest: tuple[float, str | None] = (0.0, None)
        machines = self._read(
            L.SynchronousMachines,
            p=F.p,
            s=F.ratedS,
            target=F.RegulatingControl.targetValue,
        )
        for row, name in machines:
            buses = self._buses(row.mRID, 1)
            if buses is None:
                continue
            if _missing(row.p) or _missing(row.s):
                self.fail(row.mRID, "has no p or ratedS")
                continue
            target = row.target
            if _missing(target) and fallback:
                # The solved voltage is what the grid was found at; the nominal
                # one is what is left when the graph has no state.
                target = solved.get(row.mRID, self.kv[buses[0]])
            if _missing(target):
                self.fail(row.mRID, "has no voltage target to regulate to")
                continue
            self.rated_s[name] = row.s
            parameters = dict(self._defaults(name, row.s))
            found = dynamics.get(row.mRID, {})
            parameters.update(
                {
                    c: found[c]
                    for c in _DYNAMICS
                    if c in found and not _missing(found[c])
                }
            )
            absent = [c for c in _DYNAMICS if _missing(parameters.get(c))]
            if absent:
                self.fail(
                    row.mRID,
                    f"has no value for {', '.join(absent)}; "
                    "add dynamics to the graph or pass defaults",
                )
                continue
            bus = buses[0]
            kv = self.kv[bus]
            self.used.add(bus)
            self._add(
                "generators",
                row.mRID,
                name,
                bus,
                row.s,
                kv,
                -row.p,
                target / kv,
                *(parameters[c] for c in _DYNAMICS),
            )
            largest = max(largest, (row.s, bus), key=lambda pair: pair[0])

        self.slack = self.options.get("slack_bus") or largest[1]
        if self.slack is None and not machines:
            self.fail("slack_bus", "no machine to take it from; pass one")

    def converters(self) -> None:
        """PowerElectronicsConnections, each a TOPS ``VSC`` that injects its p and q.

        The graph's ``p`` and ``q`` are what the unit draws, so generation is
        negative there and positive in ``P_setp``. The controller's parameters
        come from ``defaults`` under ``"VSC"``. No preset scales them with a
        rating, so the converter's ``ratedS`` is not read.
        A parameter ``defaults`` gives that TOPS's ``VSC`` has not is left out,
        and an :class:`~lazycim.sim.UnknownDefaultWarning` names it.
        """
        unknown: set[str] = set()
        for row, name in self._read(L.PowerElectronicsConnections, p=F.p, q=F.q):
            buses = self._buses(row.mRID, 1)
            if buses is None:
                continue
            if _missing(row.p) or _missing(row.q):
                self.fail(row.mRID, "has no p or q")
                continue
            # The built-in layer always holds "VSC", and a layer only adds to it.
            given = self._defaults(name, 0.0)["VSC"]
            unknown.update(given.keys() - _VSC_DEFAULTS.keys())
            absent = [c for c in _VSC_DEFAULTS if _missing(given.get(c))]
            if absent:
                self.fail(
                    row.mRID,
                    f"has no value for {', '.join(absent)}; pass them in defaults",
                )
                continue
            self.used.add(buses[0])
            self._add(
                "vsc",
                row.mRID,
                name,
                buses[0],
                -row.p,
                -row.q,
                *(given[c] for c in _VSC_DEFAULTS),
            )
        if unknown:
            warnings.warn(
                f"defaults gives VSC no parameter {', '.join(sorted(unknown))}; "
                f"TOPS's VSC has {', '.join(_VSC_DEFAULTS)}",
                UnknownDefaultWarning,
                skip_file_prefixes=_LAZYCIM,
            )

    def _not_exported(self, terminals) -> None:
        """List and warn of the equipment with terminals that has no row.

        What was read for a row is exported, or reported if it cannot be; the
        switches merged in a bus-branch model and what carries no power of its
        own need none.
        """
        handled = set(self.read) | set(switch_states(self.tables))
        for token in _NO_ROW:
            handled.update(
                self.tables.query(token).to_dataframe(mRID=F.mRID).get("mRID", ())
            )
        left = sorted(
            {e for e in terminals.get("equipment", ()) if isinstance(e, str)} - handled
        )
        if not left:
            return
        for mrid in left:
            if mrid not in self._class_of:
                try:
                    self._class_of[mrid] = type(self.repo.from_mRID(mrid)).__name__
                except ValueError:
                    self._class_of[mrid] = "an unknown class"
            self.ids["not_exported"][mrid] = self._class_of[mrid]
        count = Counter(self.ids["not_exported"].values())
        kinds = ", ".join(f"{n} {cls}" for cls, n in sorted(count.items()))
        what = (
            "1 piece of equipment has no TOPS row and is"
            if len(left) == 1
            else f"{len(left)} pieces of equipment have no TOPS row and are"
        )
        warnings.warn(
            f"{what} left out of the model: {kinds}. "
            "sim.ids['not_exported'] lists them.",
            UnexportedEquipmentWarning,
            skip_file_prefixes=_LAZYCIM,
        )

    def _unreachable(self) -> set[str]:
        """The buses no branch in service joins to the slack bus: de-energised.

        TOPS solves one connected grid: a bay between two open breakers, or a
        substation whose only line is out, makes its load flow fail. With
        ``unreachable="drop"`` they are left out, with what is on them; with
        ``"keep"`` they stay, and the caller decides.
        """
        if self.slack is None:
            return set()
        if self.slack not in self.used:
            self.fail("slack_bus", f"{self.slack} is not a bus of the model")
            return set()

        in_service = [
            (row[1], row[2])
            for component in ("lines", "transformers")
            for row in self.rows[component]
            if row[-1]
        ] + [(row[1], row[2]) for row in self.rows["switches"] if row[3]]
        return self.used - reachable(self.slack, in_service)

    def _forget(self, gone: dict[str, set[str]]) -> None:
        """Take the rows :func:`drop_unreachable` left out of :attr:`ids` too."""
        for component, names in gone.items():
            for name in names:
                mrid = self.ids[component].pop(name, None)
                if component in _BRANCH_TABLES:
                    self.ids["out_of_service"].pop(mrid, None)
                self.ids["added"].pop(f"{component}/{name}", None)

    def controllers(self) -> None:
        """Governors, exciters and stabilizers, each a row of its TOPS model."""
        machine = {mrid: name for name, mrid in self.ids["generators"].items()}
        for found in read_controllers(self.tables):
            name = machine.get(found.machine)
            if name is None:
                continue  # a machine that is not exported has nothing to control
            spec = SPECS.get(found.cls)
            if spec is None:
                self.fail(found.mrid, f"is a {found.cls}, which has no TOPS model")
                continue
            reason = spec.check(found.attrs)
            if reason:
                self.fail(found.mrid, reason)
                continue

            given = self._defaults(name, self.rated_s[name]).get(spec.model, {})
            values = {}
            for column, source in spec.columns.items():
                value = (
                    source(found.attrs) if callable(source) else found.attrs.get(source)
                )
                values[column] = given.get(column) if _missing(value) else value
            absent = [c for c, v in values.items() if _missing(v)]
            if absent:
                self.fail(
                    found.mrid,
                    f"has no value for {', '.join(absent)}; "
                    "add it to the graph or pass defaults",
                )
                continue
            if name in self.ids.get(spec.group, {}):
                self.fail(found.mrid, f"is a second {spec.group} for {name}")
                continue

            header = ["name", "gen", *spec.columns]
            table = self.controller_tables.setdefault(spec.group, {}).setdefault(
                spec.model, [header]
            )
            table.append([name, name, *values.values()])
            self.ids.setdefault(spec.group, {})[name] = found.mrid

        if self.options.get("add_controllers"):
            self._add_controllers()

    def _add_controllers(self) -> None:
        """A ``TGOV1`` and a ``SEXS`` for each exported machine the graph has none for."""
        for group, model in (("gov", "TGOV1"), ("avr", "SEXS")):
            spec = _SPECS_BY_MODEL[model]
            for name, mrid in self.ids["generators"].items():
                if name in self.ids.get(group, {}):
                    continue
                given = self._defaults(name, self.rated_s[name])[model]
                table = self.controller_tables.setdefault(group, {}).setdefault(
                    model, [["name", "gen", *spec.columns]]
                )
                table.append([name, name, *(given[c] for c in spec.columns)])
                # There is no CIM object for it: it points at its machine.
                self.ids.setdefault(group, {})[name] = mrid
                self.ids["added"][f"{group}/{name}"] = mrid
