# Changelog

## [0.3.3](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.3.2...lazycim-v0.3.3) (2026-12-11)


### Features

* **backends:** add FusekiBackend and prove TDB2 transactions for history ([#72](https://github.com/p-swamp/LazyCIM/issues/72)) ([9cde5ad](https://github.com/p-swamp/LazyCIM/commit/9cde5adfbb4a0494ac4323224fa0c6b1909ba7ce))
* **backends:** add FusekiBackend for Apache Jena Fuseki datasets ([123d66a](https://github.com/p-swamp/LazyCIM/commit/123d66a90853702c80e6483b13567b735a0a09fc))


### Documentation

* list FusekiBackend wherever the other backends appear ([1e991a7](https://github.com/p-swamp/LazyCIM/commit/1e991a71c79d0f77e847c025c4af217ff3a4db00))

## [0.3.2](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.3.1...lazycim-v0.3.2) (2026-12-03)


### Features

* **sim:** export PowerElectronicsConnections to TOPS as VSCs ([96ec7c9](https://github.com/p-swamp/LazyCIM/commit/96ec7c9ee3f9142b60585e4fe731e9c5f0343228))
* **sim:** export wind and solar to TOPS as VSCs ([#68](https://github.com/p-swamp/LazyCIM/issues/68)) ([d31f70c](https://github.com/p-swamp/LazyCIM/commit/d31f70cae229b3f1f6200b8796da9bc6ea71bab9))
* **sim:** LiveTops follows a converter's setpoint ([3b17281](https://github.com/p-swamp/LazyCIM/commit/3b17281daa9e4df55b103219410774d45c6292b4))
* **sim:** warn of a VSC parameter defaults gives that TOPS has not ([5cf2cfe](https://github.com/p-swamp/LazyCIM/commit/5cf2cfe6c40c106382984b75c1cc65db8c5dcbc3))
* **sim:** warn of equipment the TOPS exporter has no row for ([992c846](https://github.com/p-swamp/LazyCIM/commit/992c846e598822ad2a9deb4871a752aaaa51d8a4))
* support Python 3.15 ([969b9c6](https://github.com/p-swamp/LazyCIM/commit/969b9c66177f5ab38c1283aee4f42ad905a6bac9))
* support Python 3.15 ([#65](https://github.com/p-swamp/LazyCIM/issues/65)) ([c55a4dd](https://github.com/p-swamp/LazyCIM/commit/c55a4dd2c1d13779f54447d950ff4c15e5d5764f))


### Bug Fixes

* **sim:** point UnexportedEquipmentWarning at the caller's code ([05b8597](https://github.com/p-swamp/LazyCIM/commit/05b85978afb378401bf636122153330ecbded1ce))


### Documentation

* **sim:** a function of defaults is also called with converter names ([25b390d](https://github.com/p-swamp/LazyCIM/commit/25b390dbe8ce6b996fb1079f2e9d72d44fdf4567))
* **sim:** wind, solar and other converters, and what has no TOPS row ([15b186c](https://github.com/p-swamp/LazyCIM/commit/15b186c8df8e3dfcb57f7ccc0253671273634d18))

## [0.3.1](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.3.0...lazycim-v0.3.1) (2026-11-06)


### Features

* **sim:** LiveTops keeps an island formed while running live ([d8a398d](https://github.com/p-swamp/LazyCIM/commit/d8a398ddfe7cc4553a5b35a2eacbece2fbb82450))
* **sim:** LiveTops keeps an island formed while running live ([#63](https://github.com/p-swamp/LazyCIM/issues/63)) ([91237f1](https://github.com/p-swamp/LazyCIM/commit/91237f1860f2f110d965440ea6ea0d33a26e95cc))
* **sim:** unreachable="keep" keeps the parts the slack bus cannot reach ([bb73d6e](https://github.com/p-swamp/LazyCIM/commit/bb73d6e5d54350b947bf8cd2b692500c67cca7f4))


### Documentation

* **sim:** islands while following ([d7357af](https://github.com/p-swamp/LazyCIM/commit/d7357af04e59a15deed1daa5b66ca7273fbd199c))

## [0.3.0](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.2.3...lazycim-v0.3.0) (2026-11-05)


### ⚠ BREAKING CHANGES

* the `tops` extra requires tops>=0.6 (was >=0.3).
* **sim:** a model leaves out what the slack bus cannot reach, so it can have fewer buses than nodes and the open breakers that bound a de-energised bay are no longer rows. Every `Switch` row carries a complex `y`, so a model with switches is no longer JSON. `switch_admittance` defaults to `-1e4j` where it was unset.
* **sim:** the default topology is `node_breaker`, so a model has a bus per ConnectivityNode and its switches are in `model["switches"]` and `ids["switches"]`. Pass `topology="bus_branch"` for the old buses. `switches_as_branches`, `open_switches`, `open_impedance` and `switch_impedance` are removed, as is `lazycim.sim.tops.disconnect_open_switches`; `ids["lines"]` no longer holds switches and `ids["open_switches"]` is gone.
* **sim:** `RowChange.component` and the `added`/`removed` entries of a `SimDelta` name a table of a per-model component as `component/Model`: `generators/GEN` where it was `generators`, `pll/PLL1` where it was `pll`.
* the `tops` extra requires tops>=0.6 (was >=0.3).

### feature

* LazyCIM ↔ TOPS 0.6: a live simulation that follows the graph ([#58](https://github.com/p-swamp/LazyCIM/issues/58)) ([3f3123a](https://github.com/p-swamp/LazyCIM/commit/3f3123ae64c4c8f7ad61a1dabfc5817c66e9275e))


### Features

* **sim:** add controllers to the machines the graph gives none ([f2ef8b3](https://github.com/p-swamp/LazyCIM/commit/f2ef8b3b952150f99cdba0a57632557a78242f03))
* **sim:** apply a SimDelta to a running TOPS system ([a3bdd6b](https://github.com/p-swamp/LazyCIM/commit/a3bdd6b79bb899cdc6706ac11fb4677c8a46700a))
* **sim:** current limits and isolating breakers of a branch end ([6e5390b](https://github.com/p-swamp/LazyCIM/commit/6e5390ba5dc408ef39135c0624b5713630c6ebac))
* **sim:** defaults can name a typical model, and IEEET1 has a typical T_r ([3acd191](https://github.com/p-swamp/LazyCIM/commit/3acd191acfa002d6bf149832673884d96fa53955))
* **sim:** export switches as TOPS Switch rows, with a topology option ([6170ec7](https://github.com/p-swamp/LazyCIM/commit/6170ec7e4b07657cc3e5a770bc67362dbc4e6e0c))
* **sim:** find the buses a start bus reaches through its links ([7b20fcf](https://github.com/p-swamp/LazyCIM/commit/7b20fcfa27a53001f8be1ab66f669c2ff682b45c))
* **sim:** keep out-of-service branches as rows ([30369ab](https://github.com/p-swamp/LazyCIM/commit/30369ab491538869bd8689e4a464375239ae5c4c))
* **sim:** leave out the parts the slack bus cannot reach ([05efbc0](https://github.com/p-swamp/LazyCIM/commit/05efbc016c6da399594d1b06c8870eac147b2c8a))
* **sim:** let connectivity_buses leave zero-impedance lines unmerged ([d85cbff](https://github.com/p-swamp/LazyCIM/commit/d85cbff5c3f0761b82cba14d581b7b13be39b5ba))
* **sim:** LiveTops, a TOPS simulation that follows the graph ([cd6014d](https://github.com/p-swamp/LazyCIM/commit/cd6014df903544920f5604373dfde1bf86fc5c4b))
* **sim:** open and close switches, and say what the simulation changed ([c9aeb7e](https://github.com/p-swamp/LazyCIM/commit/c9aeb7ee61dd9c209c629d07a57ba938b88c3bb6))
* **sim:** read voltage, frequency and current by CIM object ([50033d8](https://github.com/p-swamp/LazyCIM/commit/50033d8d0ddb2023369e88679765f63be8d0b3ba))
* **sim:** typical machine and controller data from TOPS's bundled models ([52441af](https://github.com/p-swamp/LazyCIM/commit/52441aff2341b11edb69e1260e42e3589dec45f8))


### Bug Fixes

* **ci:** real-time TOPS solver call, and time for the unit and integration tiers ([#61](https://github.com/p-swamp/LazyCIM/issues/61)) ([1372adc](https://github.com/p-swamp/LazyCIM/commit/1372adcda6418e73868b09a394e3293578cae425))
* **namespaces:** build NamespaceAliasWarning again from its arguments ([09c9caf](https://github.com/p-swamp/LazyCIM/commit/09c9caf4dd4fa9f08114b4fe7cea978a8ce3343d))
* **sim:** a line end shared with other equipment has no isolating breakers ([c142d11](https://github.com/p-swamp/LazyCIM/commit/c142d117d3e8b9317b4e92bfc47d511fdbd4d001))
* **sim:** export each switch once ([a650009](https://github.com/p-swamp/LazyCIM/commit/a650009e72ef73dd506f4663e8cd2ebff05e2b07))
* **sim:** give the real-time solver its voltages by name ([447f8dd](https://github.com/p-swamp/LazyCIM/commit/447f8dde0f3154deb6e59f1dcc4b145149de526f))
* **sim:** pass v0 and t_end to the TOPS solver by name in the tests ([0b64d25](https://github.com/p-swamp/LazyCIM/commit/0b64d256d484f55f6d03eaa61c96567c774d20bf))
* **sim:** satisfy mypy in LiveTops ([c8e3280](https://github.com/p-swamp/LazyCIM/commit/c8e328055c6203335d7086ce1944ebc79b0e997c))
* **sim:** use the TOPS 0.6 API in the notebooks and docs ([525c99c](https://github.com/p-swamp/LazyCIM/commit/525c99c93f7af071f2b3c53c77b87ec9337c9d08))


### Performance

* **frame:** compare a refreshed frame by column, resolve each mRID once ([0e1f5b7](https://github.com/p-swamp/LazyCIM/commit/0e1f5b72847da7ff0a51436dcbad41a318d284d5))


### Documentation

* **examples:** rewrite the TOPS notebooks on LiveTops ([7a108ae](https://github.com/p-swamp/LazyCIM/commit/7a108ae586b5deed1cadd8322bb341979b7b7209))
* **sim:** simulating in TOPS with LiveTops ([fc1076b](https://github.com/p-swamp/LazyCIM/commit/fc1076b2b7780f4cad029aecb9bf992fa82039ae))


### Refactoring

* **sim:** diff every model table of a group ([e89d9c8](https://github.com/p-swamp/LazyCIM/commit/e89d9c812363506eb969e010ec9c92971384fb69))


### Build

* require tops 0.6 and run the TOPS tests in CI ([a0038af](https://github.com/p-swamp/LazyCIM/commit/a0038af8881c9c215d5127f9a15d19120164a578))

## [0.2.3](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.2.2...lazycim-v0.2.3) (2026-11-03)


### Features

* **corpus:** pin the Nordic44 DiagramLayout data and its RDFS profile ([3c91253](https://github.com/p-swamp/LazyCIM/commit/3c9125367667334bda29d00ecc63409ffc9a49e5))
* **viz:** add Layout, its sidecar and automatic layouts ([35fffcd](https://github.com/p-swamp/LazyCIM/commit/35fffcda1374fe8150107a962fcc524181e453be))
* **viz:** add paper presets and a colour-blind-safe voltage palette ([e4d9b25](https://github.com/p-swamp/LazyCIM/commit/e4d9b25bbef190df949a5c4f001a9a7357984847))
* **viz:** add scene primitives, IEC symbols and label placement ([fbb2a23](https://github.com/p-swamp/LazyCIM/commit/fbb2a23d1a3c6cbc0c263e12fec87007e17f98d6))
* **viz:** build a topology scene, with overlays and a legend ([4004395](https://github.com/p-swamp/LazyCIM/commit/40043959bc880c5be16c7966f580e5fbfacb6136))
* **viz:** build single-line diagrams ([9db15d2](https://github.com/p-swamp/LazyCIM/commit/9db15d2b722adbd3e22667e326beedfc809affac))
* **viz:** choose the map projection of a geographic layout ([cd251cb](https://github.com/p-swamp/LazyCIM/commit/cd251cba89f881fcb0da509f99b7ef99cb91738d))
* **viz:** choose what to draw with composable selections ([0b13095](https://github.com/p-swamp/LazyCIM/commit/0b13095da328f78cc7e86767e4c7e925d0de95a1))
* **viz:** clip a polygon to a box, and fill a region without its outline ([4eb89a7](https://github.com/p-swamp/LazyCIM/commit/4eb89a7cdff936e7505cd70b64908c26047ef224))
* **viz:** draw land and sea under a map with figure.land() ([982268d](https://github.com/p-swamp/LazyCIM/commit/982268d118c993e9f101a1721aaa1b9ec8bdc581))
* **viz:** draw maps in any coordinate system pyproj knows ([addd97f](https://github.com/p-swamp/LazyCIM/commit/addd97f4ec3dd5cca13ce2ec2d51f8be705ece27))
* **viz:** explore a drawing as interactive Plotly HTML ([281d578](https://github.com/p-swamp/LazyCIM/commit/281d578a6283960141071c29daa5e018e3a68d02))
* **viz:** extract a GridGraph from a repository ([69febfc](https://github.com/p-swamp/LazyCIM/commit/69febfcbb420d90c16ecbb6967d2b6168ba1c744))
* **viz:** place a grid on its GL coordinates or a DL diagram ([8ed2f85](https://github.com/p-swamp/LazyCIM/commit/8ed2f85f1913165ac5b67f32a2a0d32293e2c389))
* **viz:** plan busbar ports and route orthogonal links ([72d1009](https://github.com/p-swamp/LazyCIM/commit/72d10091c886b34d84039cf2c7bebb35258b3dc5))
* **viz:** register a kind again from a notebook, and unregister one ([80b8456](https://github.com/p-swamp/LazyCIM/commit/80b84561c742edc67c8d6dd5884fa70fe8887e5f))
* **viz:** show a solved case: voltages, loading and flows ([4a33b9a](https://github.com/p-swamp/LazyCIM/commit/4a33b9a14c021d0b5103bc90455c89300787a287))
* **viz:** warn about targets a figure does not have, and check value options at once ([580368d](https://github.com/p-swamp/LazyCIM/commit/580368db5756ec796eb58da11f931ea82654b458))
* **viz:** write drawings as TikZ for LaTeX ([b59cb93](https://github.com/p-swamp/LazyCIM/commit/b59cb9372e9d9618f6b5cf843e1eef7f6e829d36))


### Bug Fixes

* **viz:** draw a figure again after its layout is edited ([85c0b73](https://github.com/p-swamp/LazyCIM/commit/85c0b736de1f9f67a4a50e6ee0dc6a0dcc7fa0f1))
* **viz:** give links separate tracks when their channels only overlap ([f1e02ed](https://github.com/p-swamp/LazyCIM/commit/f1e02ed2fd5988b3f84fc15e1093dc9539c4033a))
* **viz:** keep shapes on a Mercator map ([df8250d](https://github.com/p-swamp/LazyCIM/commit/df8250d72028cfdeb3ff85f0d11e12d14d13d252))
* **viz:** let level="auto" choose a level the kind can draw ([f54710c](https://github.com/p-swamp/LazyCIM/commit/f54710cdd92b54e152d75e46b1bbed3c0ede4cb9))
* **viz:** make the stress layout reproducible everywhere, and stop it when it settles ([71b8a5e](https://github.com/p-swamp/LazyCIM/commit/71b8a5eb82d31cc01aafdc448c331e82bf053afd))
* **viz:** paint Plotly traces in the scene's drawing order ([ce1e4bc](https://github.com/p-swamp/LazyCIM/commit/ce1e4bcedaf830b89f919aa6ca8e68bc04a59142))
* **viz:** read the coordinate system a model's positions are in ([ffca928](https://github.com/p-swamp/LazyCIM/commit/ffca92801e9ac548979083c436587895644f3a8c))
* **viz:** route single-line diagram links round the bars they do not join ([e1765be](https://github.com/p-swamp/LazyCIM/commit/e1765bebc43d8fd3247dc9707c8dfbd70339080e))
* **viz:** size the page to the bars a layout gives a length ([b5b6242](https://github.com/p-swamp/LazyCIM/commit/b5b624250c61deff6adc22d3709e1c9efc723c19))
* **viz:** skip non-finite values and flows, and read numbers one way ([8a7445d](https://github.com/p-swamp/LazyCIM/commit/8a7445deb7207365a5bc51a8e8b6f61326933836))
* **viz:** turn round a flow read at a branch's far end, and load each end on its own ([6f61fa7](https://github.com/p-swamp/LazyCIM/commit/6f61fa79757386585b793acbfee30de120027727))
* **viz:** write any colour as six hex digits in TikZ ([7721c18](https://github.com/p-swamp/LazyCIM/commit/7721c186f042f547117a46079194b31891878b03))


### Performance

* **viz:** lay out large grids by sparse stress ([1309d2e](https://github.com/p-swamp/LazyCIM/commit/1309d2e940a26d29777c1f0294511d0b9f032768))


### Documentation

* **examples:** add notebooks that draw Nordic44 and Svedala ([d901fd1](https://github.com/p-swamp/LazyCIM/commit/d901fd18cd341ff8876611d5462060e51f88ff3d))
* **viz:** add the drawing guide and API reference ([39be558](https://github.com/p-swamp/LazyCIM/commit/39be558025867122966013235d4c18b4873d602a))

## [0.2.2](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.2.1...lazycim-v0.2.2) (2026-10-16)


### Features

* add Oxigraph backends (embedded and server) and fix the documentation audit findings ([#46](https://github.com/p-swamp/LazyCIM/issues/46)) ([db692e4](https://github.com/p-swamp/LazyCIM/commit/db692e432fe01577e29248b2537e77b2ffd3b2e8))


### Documentation

* **examples:** add a notebook that edits and exports Nordic44 through Oxigraph ([014630b](https://github.com/p-swamp/LazyCIM/commit/014630bcfb9e67acbf955fb9fccedc1a0225962b))
* **examples:** drop a noqa ruff does not need and format the Oxigraph notebook ([da3b6d2](https://github.com/p-swamp/LazyCIM/commit/da3b6d256419e8c794a0b5456c95d1cd574af35a))

## [0.2.1](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.2.0...lazycim-v0.2.1) (2026-10-14)


### Features

* **frame:** build a table from a query that keeps its rows and columns ([4d9c2e4](https://github.com/p-swamp/LazyCIM/commit/4d9c2e442bdcb94e33fd693d8131f817b6b103cc))
* **frame:** refresh a frame with what its cache policy has expired ([deb5dc1](https://github.com/p-swamp/LazyCIM/commit/deb5dc11e5924a2a5f2edd302124e0b3935559ae))
* **frame:** refresh can look for added and lost rows, or ignore the policy ([cdd358f](https://github.com/p-swamp/LazyCIM/commit/cdd358f21c40c796642cd376fc1a5df0e918b65d))
* **sim:** refresh a model and say what changed ([1b30865](https://github.com/p-swamp/LazyCIM/commit/1b30865e552937e98e1ec5c006e990b7ad1cac6f))
* **sim:** refresh a simulator model from the store, at the cost of what expired ([#42](https://github.com/p-swamp/LazyCIM/issues/42)) ([5a5de73](https://github.com/p-swamp/LazyCIM/commit/5a5de73356cf8edcccbde3f47c1edd340e1814fb))
* **sim:** refresh a TOPS model from the tables the cache policy expired ([1a90761](https://github.com/p-swamp/LazyCIM/commit/1a90761d944d14d925bca1270ab1f73077b1b8c2))


### Performance

* **frame:** refresh many frames in one batch and one membership query ([ce17f80](https://github.com/p-swamp/LazyCIM/commit/ce17f801d7f90bea6f6401a0eb3769eb814e3149))


### Documentation

* **sim:** describe refreshing several frames and the cost on Nordic44 ([a65ea8b](https://github.com/p-swamp/LazyCIM/commit/a65ea8b531aa7380c0ca562a58dc3fe68db562da))
* **sim:** explain refreshing a table and a simulator model ([18e2779](https://github.com/p-swamp/LazyCIM/commit/18e27799e81aad017321106bdf8fcf2bfa6e982f))

## [0.2.0](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.6...lazycim-v0.2.0) (2026-10-14)


### ⚠ BREAKING CHANGES

* settle a short name by one rule, and drop ambiguity=
* name namespace aliases outright, and drop namespace_aliases=suggest
* read the predicate catalog from the vocabulary, not by scanning the data
* find a namespace alias by one bounded probe, not by listing the data
* drop namespace_mode=discover

### Features

* add a namespace registry and the warnings and view that describe it ([ece10bf](https://github.com/p-swamp/LazyCIM/commit/ece10bfbf725287fddfbae905a2e0bb948dedad1))
* commit in one update request when the backend can apply a change set ([f30f2ec](https://github.com/p-swamp/LazyCIM/commit/f30f2ec7cb5cdb0b72a80ceb38b51a4cb65cee5d))
* compile queries against the predicates of every namespace ([d797b41](https://github.com/p-swamp/LazyCIM/commit/d797b41d8d1c0d1cf9e725409e9f1b7290635fd9))
* configure namespaces on the repository and read a backend's prefixes ([fbde9b1](https://github.com/p-swamp/LazyCIM/commit/fbde9b1abd9b308ae314bf322cf37ca4a90dfe6c))
* find a namespace alias by one bounded probe, not by listing the data ([4ce2b0f](https://github.com/p-swamp/LazyCIM/commit/4ce2b0f0672a6e3002da61f6edc6a35f4f61b2ea))
* let a query for a class find the instances of its subclasses ([8fb0aca](https://github.com/p-swamp/LazyCIM/commit/8fb0aca6bad98c1ca14fcf782f7eebf852915a4b))
* let the GraphDB backend apply a change set in one request ([c88eca6](https://github.com/p-swamp/LazyCIM/commit/c88eca64010beded29780f9108eeb2184559f393))
* look a class or predicate in an aliased data namespace up as the ontology's ([780a897](https://github.com/p-swamp/LazyCIM/commit/780a89715df2e297c761c2d1f46fdb73f2322b42))
* name a field, class or namespace with its prefix ([969f52d](https://github.com/p-swamp/LazyCIM/commit/969f52d61d13a3fc49700497f166740e0bf6cee2))
* name namespace aliases outright, and drop namespace_aliases=suggest ([d3a7eba](https://github.com/p-swamp/LazyCIM/commit/d3a7eba42b453be7931170ff26ad6498425e96ce))
* **named-graphs:** describe which named graph holds each profile and vocabulary ([b91b3d1](https://github.com/p-swamp/LazyCIM/commit/b91b3d1d6c176eebf9dc62fef28747acad3a16fd))
* **named-graphs:** read a store that keeps each profile in its own named graph ([f0035f0](https://github.com/p-swamp/LazyCIM/commit/f0035f070240f5b5210123c9d2e072607da58a9d))
* **named-graphs:** warn when a store with named graphs is written without a layout ([40d238a](https://github.com/p-swamp/LazyCIM/commit/40d238a9878a5c6fbf2f7e755ac8d9a83f19f56f))
* **named-graphs:** write each change to the named graph that holds it ([d9a2fb7](https://github.com/p-swamp/LazyCIM/commit/d9a2fb73b0bf168275c957968e85ac2c4420d16c))
* pass every query through one dataset clause ([68e2189](https://github.com/p-swamp/LazyCIM/commit/68e21890f600bf7f6c000370524b92bb8aadf0dd))
* put a dataset clause in front of a query's WHERE clause ([7597da7](https://github.com/p-swamp/LazyCIM/commit/7597da7481c88d0201e459ad7155a851cf2eabae))
* query abstract classes without a reasoner, document namespaces (namespace correctness 5/5, follows #N4) ([#25](https://github.com/p-swamp/LazyCIM/issues/25)) ([fa44052](https://github.com/p-swamp/LazyCIM/commit/fa44052e38f725ad6c008d5300bcd7ca4b630aad))
* query every namespace, add qualified names and namespace aliases (namespace correctness 4/5, follows #N3) ([#24](https://github.com/p-swamp/LazyCIM/issues/24)) ([360401e](https://github.com/p-swamp/LazyCIM/commit/360401e16183084aa8df8bf8fd9c1750ec4f62b0))
* read and write stores that keep each CGMES profile in its own named graph (namespace correctness follow-up) ([#41](https://github.com/p-swamp/LazyCIM/issues/41)) ([f2aa65a](https://github.com/p-swamp/LazyCIM/commit/f2aa65ae3dc8fd4d567e55924869f5fa94cca362))
* read cims:dataType so the ontology can tell an attribute from a link ([9184763](https://github.com/p-swamp/LazyCIM/commit/9184763e853f78942a68db97e8dba5ff6b6844db))
* read the predicate catalog across every namespace in one query ([a52b5f0](https://github.com/p-swamp/LazyCIM/commit/a52b5f06126e961270e1b8edf0107f200918a228))
* read the predicate catalog from the vocabulary, not by scanning the data ([6753ccb](https://github.com/p-swamp/LazyCIM/commit/6753ccbb15c67d9b36c64db011eb5314bdbbc2e0))
* settle a short name by one rule, and drop ambiguity= ([b44c4b6](https://github.com/p-swamp/LazyCIM/commit/b44c4b63b7cffe852985896d0064415efbe50ed6))
* tell apart the predicates one short name can mean on a class ([b9cae4a](https://github.com/p-swamp/LazyCIM/commit/b9cae4ac1eabbed10ca1a0d1c299a396e7b3b313))
* treat a data namespace as the ontology's when the names agree ([dc34fa6](https://github.com/p-swamp/LazyCIM/commit/dc34fa6e553e99891f2df8401ed1e9745bb32e1e))


### Bug Fixes

* ask the store again when namespace discovery failed ([9f0709d](https://github.com/p-swamp/LazyCIM/commit/9f0709d490fb6260282f7327264278ad456109d9))
* export each TOPS load once now that a class query includes its subclasses ([42da210](https://github.com/p-swamp/LazyCIM/commit/42da210f0edbe55affdc8bb6ca02a81c2123e3de))
* keep a stored 1 and true apart when an edit removes the old value ([ccd9e7d](https://github.com/p-swamp/LazyCIM/commit/ccd9e7d4646944738bf7e823d5fc102bce99e153))
* keep the last edit when a predicate is edited under two spellings ([28314f9](https://github.com/p-swamp/LazyCIM/commit/28314f94fc0ac20baefd13fdff61c0fb0d274698))
* keep the terms a refresh reads, so a later edit removes what the store holds ([1fd617b](https://github.com/p-swamp/LazyCIM/commit/1fd617bc1129f71e5c19dd9ac9f68d7bc73d8c4b))
* let a refresh update what qualified access reads per predicate ([71dd9df](https://github.com/p-swamp/LazyCIM/commit/71dd9df408af59595a56f3809b01f6514702c618))
* list the classes of a type pattern in the same order on every run ([9a81959](https://github.com/p-swamp/LazyCIM/commit/9a819596646c47f6a49b93a58b439a5407f695f7))
* read a literal that looks like a URL as a literal ([241d0df](https://github.com/p-swamp/LazyCIM/commit/241d0dfe7dad6447c0d7829115452f412482de7d))
* read a plain literal in a string field as a string ([1a95fb5](https://github.com/p-swamp/LazyCIM/commit/1a95fb5e64fe15c3772e26bfb004df6c7b87d3da))
* read L.Switches as the Switch class, and keep grounding switches out of buses ([848f694](https://github.com/p-swamp/LazyCIM/commit/848f694fb2778531b6022d0eef2ecee16002191b))
* remove the exact stored term when a value is edited (namespace correctness 2/5, follows #N1) ([#22](https://github.com/p-swamp/LazyCIM/issues/22)) ([dbfa0be](https://github.com/p-swamp/LazyCIM/commit/dbfa0be83a6c6675b26f310b78f5141cf8714f06))
* remove the exact term an edit replaces and write it in the same spelling ([5cde736](https://github.com/p-swamp/LazyCIM/commit/5cde736c4529b18025b94a4b07022e31894e98b3))


### Performance

* build each loaded object with less per-object work ([25e0c2c](https://github.com/p-swamp/LazyCIM/commit/25e0c2c0a91e1779ca674681092485fab99ae9c4))
* **named-graphs:** fetch values from every named graph and keep the layout's ([10ebc9a](https://github.com/p-swamp/LazyCIM/commit/10ebc9a7c11249aa4e0c2ffbb070f9870b2a1639))
* read the whole schema once instead of class by class ([bd65e65](https://github.com/p-swamp/LazyCIM/commit/bd65e6599e2de5e036bfb7d0ace570571a45996f))


### Documentation

* describe the one name rule, alias detection by probe and named aliases ([fb1bb58](https://github.com/p-swamp/LazyCIM/commit/fb1bb58d35f44b017240fefe16438f1721c74a85))
* drop the discover mode from the namespaces guide ([750fae1](https://github.com/p-swamp/LazyCIM/commit/750fae1ccb8c5019109f828e0e667bb626d9b6eb))
* explain namespaces, qualified names, aliases and subclass queries ([a260fcb](https://github.com/p-swamp/LazyCIM/commit/a260fcbc6cd0b7dc3d52f5befa77a82f204b2ca7))
* **named-graphs:** explain named graphs, where a change goes and what a layout costs ([4270c6a](https://github.com/p-swamp/LazyCIM/commit/4270c6a136fd1ea66a980f131d4ef2a20e3eb920))
* **named-graphs:** give the named-graph costs as the ranges measured over several sessions ([beb494f](https://github.com/p-swamp/LazyCIM/commit/beb494f22b726d1ad3bafb186b25f39a679d328c))
* say the schema is read once per repository, not once per class ([f89234b](https://github.com/p-swamp/LazyCIM/commit/f89234b5080b24287428546f9a4edca11519de9e))
* say what the first-query catalog read costs on a large store and how to skip it ([74b8e1c](https://github.com/p-swamp/LazyCIM/commit/74b8e1cfdec9ebdb5062f8a4ff37660df363c748))


### Refactoring

* drop namespace_mode=discover ([f1d2571](https://github.com/p-swamp/LazyCIM/commit/f1d2571cea97641ecfd564f127a19ba7fdf68817))

## [0.1.6](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.5...lazycim-v0.1.6) (2026-10-12)


### Features

* add a PLL to every bus with plls=True ([42297c2](https://github.com/p-swamp/LazyCIM/commit/42297c2d7a50529d044b1179b026eb7470976fba))
* add change_token and changed_since probe ([355bca1](https://github.com/p-swamp/LazyCIM/commit/355bca10da9604c2d6967f8de64593e655f96b21))
* add fresh option to query results ([f6ce1b1](https://github.com/p-swamp/LazyCIM/commit/f6ce1b193cce8549db3242f8defd6e3d4b8ac30d))
* add refresh_if_changed ([ffe953d](https://github.com/p-swamp/LazyCIM/commit/ffe953da68ab0cce373d29f11addc3397d784a3d))
* add repository.refresh_all() ([5c05cb1](https://github.com/p-swamp/LazyCIM/commit/5c05cb1b1ffab5dc75de5f5956ea2a8fb087b045))
* cache control for query results (refresh_all, fresh queries, change probe) ([#36](https://github.com/p-swamp/LazyCIM/issues/36)) ([0b905fb](https://github.com/p-swamp/LazyCIM/commit/0b905fb15b54030b4aed520e3950d3b1c82de2b9))
* export every switch as a branch with switches_as_branches ([6d01554](https://github.com/p-swamp/LazyCIM/commit/6d01554318f7dbed2510cc0882bd738e3b19677e))
* export governors, AVRs and PSSs to TOPS ([d49956e](https://github.com/p-swamp/LazyCIM/commit/d49956e6820521ae9eaf38d3a701e6ae43de2377))
* fall back to the SV or nominal voltage for a machine with no target ([28539d1](https://github.com/p-swamp/LazyCIM/commit/28539d11444b3ba5788d0868239e456755f0ecda))
* list out-of-service branches and the breakers isolating a line end ([482c36e](https://github.com/p-swamp/LazyCIM/commit/482c36e6eb3f022978101ee1c4891a3d9e59ee77))
* map every node to its bus in sim.ids ([eab0b06](https://github.com/p-swamp/LazyCIM/commit/eab0b06b9587934f57b14a27d975e7eca2f92252))


### Documentation

* document fresh queries, refresh_all and the change probe ([84e6d1c](https://github.com/p-swamp/LazyCIM/commit/84e6d1c9ca9021408ea5b14327e9997e9faafde7))
* document the new TOPS export options and topology helpers ([2b10149](https://github.com/p-swamp/LazyCIM/commit/2b101498e541ec424ade00cc8af05e2cdf8ef152))

## [0.1.5](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.4...lazycim-v0.1.5) (2026-10-12)


### Features

* add CachePolicy, which resolves a TTL per field ([416edcc](https://github.com/p-swamp/LazyCIM/commit/416edcc5f64f8e7771f00ba94bdf39a12ac82f52))
* count cache hits, expiries, refreshes and evictions ([bf339f9](https://github.com/p-swamp/LazyCIM/commit/bf339f94b6a4ef9ddbcb9a6011e1853e92ce3e18))
* expire cached fields lazily and refresh objects in place ([37df44a](https://github.com/p-swamp/LazyCIM/commit/37df44a3af1bbafa73b05b8bb0f9937b527d61a3))
* index CGMES profiles from vocabulary files or store named graphs ([126d440](https://github.com/p-swamp/LazyCIM/commit/126d440a798b4b1ef3121eca550b7da169d2bece))
* name a class field with L.Class.field ([1d462cd](https://github.com/p-swamp/LazyCIM/commit/1d462cdd2b776cf2ed61eb788273d28614c3acfd))
* **sim-exporter:** add the exporter base, registry and strict errors ([6bb99cb](https://github.com/p-swamp/LazyCIM/commit/6bb99cbaca5535bf5782ebdf30d2c69ba4473643))
* **sim-exporter:** compute buses from closed switches ([0e8e788](https://github.com/p-swamp/LazyCIM/commit/0e8e788ed7f1eb8f9aa99418b7ad71542eb38739))
* **sim-exporter:** create Nordic44 machine dynamics from the TOPS model ([a3cf1b8](https://github.com/p-swamp/LazyCIM/commit/a3cf1b8feb56db030341b391da59cd9bea9684ea))
* **sim-exporter:** export buses, branches, loads and machines to TOPS ([8c3b9bd](https://github.com/p-swamp/LazyCIM/commit/8c3b9bdb91438914f410c5f2de9be10bcf3147d4))
* **sim-exporter:** expose add_nordic44_dynamics for repositories of one's own ([7a1756d](https://github.com/p-swamp/LazyCIM/commit/7a1756dd058278616a5f8dd2fb249b6c636dc6fc))
* **sim-exporter:** merge zero-impedance lines into their bus ([074b9b9](https://github.com/p-swamp/LazyCIM/commit/074b9b96db970f6c458640fb70128a4c4efc3cf1))


### Bug Fixes

* warn about missing vocabulary graphs only for profile rules ([11b762a](https://github.com/p-swamp/LazyCIM/commit/11b762af3d9af9faddd82197f9d3b9fd74bc2705))


### Documentation

* document live data and per-field cache expiry ([d50f9fe](https://github.com/p-swamp/LazyCIM/commit/d50f9fea678c234bd242db0b8c6c89abfdb2b9d9))
* **sim-exporter:** add a notebook simulating Nordic44 in TOPS ([4c3050f](https://github.com/p-swamp/LazyCIM/commit/4c3050f524d2051d7384959cb746418c97be9889))
* **sim-exporter:** add a notebook that builds a small grid and simulates it ([7e99f44](https://github.com/p-swamp/LazyCIM/commit/7e99f441801dfac56b3cdedf3b7ec1986cf43abb))
* **sim-exporter:** add the simulator models guide and TOPS conventions ([1f1d5eb](https://github.com/p-swamp/LazyCIM/commit/1f1d5eb1602c2ff8bd27cd389bdf544ca44da9c9))
* **sim-exporter:** document the Nordic44 dynamics ([d5db24b](https://github.com/p-swamp/LazyCIM/commit/d5db24b8c90f8d497b1bbd1073a2d09553ac765d))
* **sim-exporter:** point the guide at the Nordic44 notebook ([e3eb36a](https://github.com/p-swamp/LazyCIM/commit/e3eb36ae5ea9bee9490312225355c720057c4949))
* **sim-exporter:** record TOPS model format and demo grid contents ([50f0157](https://github.com/p-swamp/LazyCIM/commit/50f01571c26e16064846b82c5bb1bb6a20958b16))

## [0.1.4](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.3...lazycim-v0.1.4) (2026-10-09)


### Features

* add lazycim.demo.load_svedala, a grid with its Network Codes ([bf942f1](https://github.com/p-swamp/LazyCIM/commit/bf942f127962f48631a136519f88bd16127d01ad))
* break routing ties by who describes the subject, then precedence ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* create missing profile files on demand ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* export an edited repository back to its CGMES files ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* export Network Code files with their W3C dcat:Dataset headers ([b9efb39](https://github.com/p-swamp/LazyCIM/commit/b9efb393e38464946da9d10f961ba7b8375b5fd6))
* export ReliCapGrid's Svedala grid and Network Codes (W3C headers, DX-PROF, own-namespace edits) ([#17](https://github.com/p-swamp/LazyCIM/issues/17)) ([a9dae90](https://github.com/p-swamp/LazyCIM/commit/a9dae908cdd6a1623bf7cc446c637cbcb155565c))
* find the type a profile file states for a subject ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* index which CGMES profile declares each predicate and class ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* keep each source file's model header and profiles ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* keep header and schema edits out of the planned files ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* offer ENTSO-E's MicroGrid as a third demo model ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* patch a CIM/XML file in place, line by line ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* patch exported files in place by default ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* pin ReliCapGrid's Svedala package and the NC profiles ([9ed7cf2](https://github.com/p-swamp/LazyCIM/commit/9ed7cf2915c077e618643a5224d470079342b3a4))
* pin the ENTSO-E MicroGrid test model as a corpus ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* place created objects, even ones with nothing but a type ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* plan each file as the statements it held that are still live ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* plan the model header each exported file carries ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* read a CIM/XML file line by line for patching in place ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* read model headers W3C first, CIM 61970-552 as fallback ([b0b8da1](https://github.com/p-swamp/LazyCIM/commit/b0b8da16ac7c4748db09ad654357fa96ad1a80ed))
* record a hash of every source file at load ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* record each ontology file as a vocabulary source ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* refuse unplaceable statements, or let a route hook decide ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* remember the identifier style of each CIM/XML file ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* remember which file each KGraphPy statement came from ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* render single CIM/XML lines through kgraphpy's serializer ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* resolve a file's profile through W3C DX-PROF, CIM versionIRI as fallback ([a1ee0bc](https://github.com/p-swamp/LazyCIM/commit/a1ee0bcc73810e6e24fb70af7238dfad8eb19ee7))
* route a new statement to the profile that declares it ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* send an edited value back to the file that stated it ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* write one planned file as CIM/XML through kgraphpy ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))


### Bug Fixes

* keep a zero-padded model version's width when bumping ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* never delete a block whose statements are staying ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* never route a statement to a file that cannot type its subject ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* replace a modified value even when the store holds it untyped ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* state an mRID only for objects that are IdentifiedObjects ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* stop a UUID in a file's path merging all its subjects ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* type an object a route hook places where no profile can ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* validate and write edits in the namespace an object is typed in ([8dc8bc2](https://github.com/p-swamp/LazyCIM/commit/8dc8bc293d25e9b5a10ae176123a65af5469a0c2))
* write non-UUID identifiers back as they were read ([c4ed879](https://github.com/p-swamp/LazyCIM/commit/c4ed87936c4ceef3b4bdec99a76dcba3c10507b0))


### Documentation

* add examples/Svedala Grid.ipynb, a tour of a grid and its Network Codes ([5947e44](https://github.com/p-swamp/LazyCIM/commit/5947e446bd9df1ef9fc13ee72d2e8596bf4c523a))
* document MicroGrid, KGVerifyPy checks and the kgraphpy path pitfall ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* document profile export, and retire the old limitation ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* document the Svedala demo model, its licence and its test tier ([b0e24d4](https://github.com/p-swamp/LazyCIM/commit/b0e24d42980a53a8e7c92e389e554f452e690a8a))
* format the exporting guide's example as ruff does ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))
* record that LazyCIM now exports CGMES profile files in Related tools ([62f7ea1](https://github.com/p-swamp/LazyCIM/commit/62f7ea12dd8099e4013763334820d2f52b0a43a4))

## [0.1.3](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.2...lazycim-v0.1.3) (2026-10-07)


### Features

* integrating cim and timeseries services ([#3](https://github.com/p-swamp/LazyCIM/issues/3)) ([bd5cf66](https://github.com/p-swamp/LazyCIM/commit/bd5cf66890b2d60f677b2bbbfc3b1cb69cd63784))


### Bug Fixes

* trigger a release ([9462844](https://github.com/p-swamp/LazyCIM/commit/946284446653a9bc0cec1f435c1958f2ae4a6292))

## [0.1.2](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.1...lazycim-v0.1.2) (2026-10-06)


### Bug Fixes

* fix eol style ([#12](https://github.com/p-swamp/LazyCIM/issues/12)) ([c368e54](https://github.com/p-swamp/LazyCIM/commit/c368e544af5467cea503a5af16a2ec67dbba24f4))
* **release:** keep pyproject.toml version in sync with the release-please manifest ([02f249d](https://github.com/p-swamp/LazyCIM/commit/02f249d5ae7a77a84aa2775bc968be08db3278a3))
* resolve pyproject.toml/release-please version drift ([#10](https://github.com/p-swamp/LazyCIM/issues/10)) ([02f249d](https://github.com/p-swamp/LazyCIM/commit/02f249d5ae7a77a84aa2775bc968be08db3278a3))

## [0.1.1](https://github.com/p-swamp/LazyCIM/compare/lazycim-v0.1.0...lazycim-v0.1.1) (2026-10-05)


### Documentation

* add Related tools page comparing LazyCIM with the CIM/CGMES ecosystem ([#6](https://github.com/p-swamp/LazyCIM/issues/6)) ([5beb730](https://github.com/p-swamp/LazyCIM/commit/5beb730665c595e10bb323fa11471b77796e5bc3))
