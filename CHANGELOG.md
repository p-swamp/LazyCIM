# Changelog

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
