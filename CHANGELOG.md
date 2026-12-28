# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Tunes (`-S/--sound`) are played through QtMultimedia instead of pygame, which is no longer a dependency. `--sound` is now only accepted with `--display qt`
- Speculos exits with an explicit error when no shared library is available for the requested model and API level
- `-a/--apiLevel` only accepts integers, and its error messages are clearer

### Deprecated

- `-m/--model`: the option is ignored, the device model is always detected from the app elf
- `-u/--usb`: a warning is now displayed when it is used, in favor of `-T/--transport`

### Removed

- Support of API levels lower than 24: apps built for API level 22 are rejected, use Speculos 0.27.8 to run them

## [0.27.8] 2026-11-20

### Fixed

- Web interface: on touchscreen models, the press is sent when the pointer goes down and the release when it goes up, so holding the click performs a long press (e.g. hold to sign)

## [0.27.7] 2026-11-19

### Fixed

- Rust apps: the `.nvm_data` segment is mapped with the app code. When it ended past the mapped code, its end (e.g. the relocation marker) was read from and written to unrelated memory, which could skip the relocation of the app on its second `os_lib_call` and make it crash

## [0.27.6] 2026-11-17

### Added

- Client: `apdu_exchange_with_status` and `ApduResponse.receive_with_status` return the response data and its status word without checking it
- Client: `get_next_event` and `wait_for_text_event` take an optional `timeout` and raise `TimeoutError` when it expires; events are read by a background thread
- API: `GET /model` endpoint returning the device model name and its screen size
- Web interface: on touchscreen models, clicking the screen sends a tap and dragging sends a swipe; the physical button controls are hidden and the screen is reloaded periodically
- CI: `os_lib_call` is tested with the app-boilerplate swap tests, Exchange calling the boilerplate as a library

### Changed

- Python 3.11 or later is required, Python 3.10 is no longer supported
- Pillow 13 is required
- Builder image: Python 3.12 instead of 3.10
- The documentation is no longer deployed when a tag is pushed

### Fixed

- NBGL text lines holding invalid UTF-8 no longer stop Speculos: undecodable bytes are replaced and a warning is logged
- Apex: `/screenshot` returns the screen as of the last refresh and caches it, as on Stax and Flex, instead of encoding a new image on each request
- Touchscreen models: concurrent `/screenshot` requests can no longer leave an outdated screenshot cached
- App NVRAM (e.g. the settings of the app) was reset to its initial content when the app called a library with `os_lib_call`

## [0.27.5] 2026-11-13

### Added

- App stack overflow detection: the stack pointer and a stack canary are checked at each syscall, and a memory fault below the app RAM is reported with its address, `pc`, `lr` and `sp` instead of a bare QEMU segmentation fault
- `--stack-guard` option: a guard page placed below the app stack stops the app at the instruction that overflows it

### Changed

- Docker image: Python 3.12 instead of 3.10, so that recent Ragger versions (1.48 and later) can be installed in it

### Fixed

- Syscalls reserved 16 registers on the app stack; only the 8 registers stacked by the SVC instruction are reserved now, the OS saving the others outside the app stack

## [0.27.4] 2026-10-19

### Fixed

- Apps built with an SDK using the `os_io_rx_app_evt` syscall never answered an APDU, as Speculos did not handle this syscall; it is now emulated

## [0.27.3] 2026-10-15

### Fixed

- VNC: screen updates were slow on Stax and Flex, as every refresh sent the whole screen to the VNC server; only the pixels that changed are sent now
- VNC: a refresh that redraws only part of the screen (e.g. a toggle) blanked the rest of it

## [0.27.2] 2026-10-08

### Fixed

- API: `/apdu` answer lost when the app exits right after sending it

## [0.27.1] 2026-09-29

### Fixed

- App NVRAM saving (`--save-nvram`): an NVRAM erase (`nvm_write` with a NULL source) made Speculos exit with "App NVRAM write attempt failed"

## [0.27.0] 2026-08-19

### Added

- Support API_LEVEL_27

### Changed

- Builder image: replaced `wget` with `curl --proto '=https'` to enforce HTTPS-only redirects
- Builder image: dependency archives now use version-agnostic filenames (`openssl.tar.gz`, `cmocka.tar.xz`, `blst.tar.gz`)
- CI: upgrade pip before installing packages in the `build` job
- Bump packages version: pyacl, werkzeug, pillow, cryptography, urllib3
- speculos Dockerfile : install dependencies from pyproject.toml (Pipfile removed)

### Fixed

- Builder image: blst checksum was never written to `SHA256SUMS`, so its integrity was not verified
- Builder image: OpenSSL built without `no-dso`, causing a linker warning about `dlopen` in static binaries
- Address Book: HMAC key derivation was wrongly subject to the calling app's derivation-path check

## [0.26.10] 2026-06-17

### Added

- Documentation: Quickstart guide with a cross-platform setup matrix (Linux/macOS/Windows, pip/Docker, Qt/Web/VNC)
- Documentation: "Get an app to run" page (ready-made ELFs, building with ledger-app-builder Docker, VS Code extension)
- Documentation: "Driving Speculos from code or an agent" page (REST API + APDU)
- Documentation: Troubleshooting page (common errors and fixes)
- `examples/quickstart/`: runnable headless launch script and a REST-API agent example
- Implement Address Book syscalls

### Changed

- Documentation: refreshed outdated macOS, Docker, usage and clients pages (removed obsolete `--model nanos`, missing `btc.elf`, manual Dockerfile edits, archived `btchip-python` references, and the obsolete `ledgerblue` version pin)
- `docker-compose.yml`: use the bundled `apps/boil.elf` and a valid default configuration
- Drop the redundant CNAME file

## [0.26.9] 2026-06-17

### Fixed

- Fix rendering of uncompressed image files with non-byte-aligned bitmaps (e.g. Nano icons)

## [0.26.8] 2026-05-11

### Changed

- Include coordinates when reporting a TextEvent

## [0.26.7] 2026-05-06

### Changed

- Introduce NBGL text line SEPH messages, to fix OCR issues with API_LEVEL_26

## [0.26.6] 2026-04-23

### Changed

- Add Montgomery curves support to sys_cx_ecpoint_is_on_curve

## [0.26.5] 2026-04-22

### Changed

- Introduce NBGL serialized events, to fix OCR issues with API_LEVEL_26

## [0.26.4] 2026-04-16

### Changed

- Restore `os_registry_get_current_app_tag` syscall

## [0.26.3] 2026-04-09

### Added
- Add the support of ZIP32 Sapling, Orchard and Register derivations
- Add the support of BIP32-like derivation with BLS12-377 curve

## [0.26.2] 2026-03-26

### Changed
- Rework and fix CI

## [0.26.1] 2026-03-25

### Fix
- Fix packaging issue: remove usage of distutils

## [0.26.0] 2026-03-25

### Added
- Add the support of the curves `Pallas`, `Vesta` and `Jubjub`
- Support API_LEVEL_26
- Support new ENDORSEMENT syscalls
- Support `os_stack_operations` syscall, to be able to get Syscall Stack usage
- Log finger touch events to file for external consumers (when `SPECULOS_FINGER_LOG` is set)

### Changed
- Remove support of python 3.9

## [0.25.13] 2025-12-09

### Fix
- Fix not working '-p' option (Use production public key for PKI)

## [0.25.12] 2025-12-08

### Fix
- Fix VNC issue

## [0.25.11] 2025-12-05

### Fix
- Fix wrong derivation path when using libs (only use main app one)

## [0.25.10] 2025-12-04

### Added
- Support throwing exceptions from OS (mainly Cx syscalls) like on real devices
- Support retrieving appflags from elf and use it for derivation
- Support retrieving derivation_path from elf and use it for derivation

## [0.25.9] 2025-11-19

### Added
- support for os_perso_get_master_key_identifier syscall
- support for BLS12-377 and Edwards BLS12-377 curves

## [0.25.8] 2025-10-13

### Changed

- Updated shared libraries for API level 25

## [0.25.7] 2025-10-01

### Changed

- Remove support of old devices: Nano S & Blue
- Remove support of old SDK versions (lower than API Level 22)

- Last tag supporting Nano S & Blue is `NanoS_Blue_baseline`

## [0.25.6] 2025-09-25

### Added

- Add support of API level 25 on all products

### Fix

- Fix crash in Apps on API levels 24 & 25 on Nano X & S+ when using \b in strings

## [0.25.5] 2025-09-12

### Fix

- Limit useless logs
- Remove timestamp from debug logs
- Missing Apex_p keyboard navigation coordinates

## [0.25.4] 2025-09-04

### Fix

- Update shared.elf library for Apex to fix issue with "More" button in long tag/value case
- Force full screen refresh on Nano
- "Fix" a race condition between ragger and speculos

## [0.25.3] 2025-08-11

### Fix

- Add missing definitions for LedgerPKI (including Apex devices)

## [0.25.2] 2025-07-28

### Changed

- Update of fonts for Apex API_LEVEL_25

### Fix

- Avoid defining strlcpy starting from glibc 2.38

## [0.25.1] 2025-07-21

### Fix

- Fix missing check of API level 25 when loading fonts

## [0.25.0] 2025-07-16

### Added

- Add support of API level 25 (Apex)

## [0.24.0] 2025-07-10

### Added

- Automatically try to find an available apdu port
- Stax/Flex navigation with keyboard:
  - Arrow Left / Right keys: Previous / Next actions in bottom right corner
  - Return: Approve button in center
  - Escape: Cancel button (review) in bottom left corner
  - Backspace: Back button in top left corner
  - M: Menu (Setting/Info) in top right corner

### Fix

- Deploy workflow: regex to correctly set the `PUSH_FLAG`

## [0.23.0] 2025-07-02

### Added

- Add support of API level 24 (IO Revamp)
- Add Curve `cv25519` support

### Fix

- Support Rust apps on Nano devices with BAGL

### Changed

- Update Shared lib ELF files for API_LEVEL 23

## [0.22.0] 2025-06-02

### Fix

- Fix nb_fonts check and make OCR working again
- Fix issue with LNX/LNSP Apps using BAGL with API_LEVEL 23
- Fix crash in nano shared lib files

### Changed

- Modular exponentiation with exponent 0 is allowed in BOLOS
- Only load pygame with --sound & suppress pygame message

## [0.21.2] 2025-04-28

### Fix

- Incorrect syscall address for API level < 23

## [0.21.1] 2025-04-25

### Fix

- Incorrect font size/address computed when starting Speculos with libraries

## [0.21.0] 2025-04-23

### Added

- Add `key1_sign_without_code_hash` endorsement syscall.

## [0.20.0] 2025-04-23

### Added

- Add support of API level 23 (Cx -> Shared)
- Implement new endorsement syscalls"
- Implement NBGL adaptations to avoid drawing outside of area/screen
- Add option `-S/--sound` allowing to play the Tunes (including the wav files)

## [0.19.0] 2025-03-31

### Changed

- Ported the code to PyQt6

## [0.18.0] 2025-03-14

### Added

- Do not rely on C_bagl_fonts to check whether an app is BAGL or NBGL

## [0.17.0] 2025-03-14

### Added

- `--save-nvram` and `--load-nvram` parameters that allow NVRAM testing
- destination boundaries verification for `nvm_write()`
- Make BAGL-based applications able to call NBGL-based libraries, or NBGL-based applications able to call BAGL-based libraries

## [0.16.0] 2025-03-05

### Changed

- Allow CORS in order to be used directly from external website (ie: [DMK Playground](https://app.devicesdk.ledger.com/))

### Fixed

- Fixed `prod-pki` option in helper usage in the good group
- Fixed `logger.warn` deprecated API

### Added

- Add `-v/--verbose` to increase verbosity. Default behavior now is to limit _werkzeug_ logs and remove timestamp from logs

## [0.15.0] 2025-02-24

### Added

- Added support for Python versions 3.12 and 3.13

### Fixed

- Fixed prod-pki option

## [0.14.0] 2025-02-06

### Changed

- Increase number of sideloaded applications to 64

## [0.13.1] 2025-01-28

### Fixed

- Re-enable the support for Python 3.9

## [0.13.0] 2025-01-27

### Added

- Add arm64 host builder
- Enable the use of test key or prod key for PKI

### Changed

- Remove support for Python versions 3.8 and 3.9
- LedgerPKI: Allow any `key ID` and `key usage` values

## [0.12.0] 2024-11-25

### Added

- NFC communication available
- Starting Speculos with the `--transport` argument allows to choose U2F, HID or NFC transport
- Flex and Stax OSes emulation always consider NFC to be up (it can't be deactivated for now)

### Changed

- Update Python dependencies (certifi, urllib3, werkzeug, zipp, requests)

## [0.11.0] 2024-11-12

### Added

- Ledger PKI support (S+/X+Stax/Flex)
- API_LEVEL_22 support (S+/X+Stax/Flex)

## [0.10.0] 2024-10-03

### Added

- Enable support for secp521r1

## [0.9.7] 2024-07-31

### Fixed

- CRC computation for API levels >= 18

## [0.9.6] 2024-07-12

### Fixed

- Fix wrong display of some image files when BPP is not properly set in area

## [0.9.5] 2024-07-03

### Added

- cxlib and fonts for Flex on API_LEVEL_21

## [0.9.4] 2024-06-27

### Added

- Add support of API_LEVEL_21 for Stax and Flex

### Fixed

- Fix size of allocated buffer when redrawing VNC framebuffer

## [0.9.3] 2024-06-20

### Fixed

- Remove the vertical alignment assertion on multiples of 4 on Stax
- Fixed the actions versions for `upload-artifact` and `download-artifact` in v4

## [0.9.2] 2024-06-19

### Added

- Add support of API_LEVEL_20 for Stax and Flex

## [0.9.1] 2024-05-14

### Fixed

- `importlib.resources` does not exists on Python 3.8

## [0.9.0] - 2024-05-06

### Added

- Finger swipe capabilities (this feature is currently only available on Flex, using the capability
  will have no effect on other devices)
- Add support of API_LEVEL_19 for Flex

### Fixed

- Replacing deprecated `pkg_resources` usages with `importlib.resources` equivalents

## [0.8.6] - 2024-04-11

### Fixed

- Fix race condition on screenshot generation
- Fix ticker pause not waiting for end of tick processing

## [0.8.5] - 2024-04-11

### Fixed

- Fix race condition on screenshot generation

## [0.8.4] - 2024-04-10

### Fixed

- Removing PyQt5 from Speculos Docker images as it is unused and triggers error on MAC.
- Fix OCR screen content reset mechanism.
- Fix library mode fonts not unloaded at os_lib_end.

## [0.8.3] - 2024-04-08

### Fixed

- Fix library mode fonts not loaded.

## [0.8.2] - 2024-04-05

### Fixed

- Fix NanoX and NanoSP handling when BAGL is used but fonts are not found in the elf.

## [0.8.1] - 2024-04-04

### Fixed

- Fixed logger initialization that lead to root log handler not being propagated to children

## [0.8.0] - 2024-04-03

### Added

- NBGL support for non-Stax devices
- Add Flex support
- Add support of API_LEVEL_18 for NanoX, NanoS+ and Flex

## [0.7.1] - 2024-02-26

### Fixed

- Specific `cache` mechanism for Python3.8 (`functools.cache` does not exists yet)

## [0.7.0] - 2024-02-26

### Changed

- Significative performance improvement on display/snapshot management
- Simplified HTTP API thread management

## [0.6.0] - 2024-02-21

### Added

- Add support for API_LEVEL_15 for Stax

## [0.5.1] - 2024-02-15

### Added

- Add possibility to set up a timeout for APDU exchange with default value to 5min

## [0.5.0] - 2024-01-11

### Added

- Attestation key or user private keys can now be configured with the new `--attestation-key`
  and `--user-private-key` arguments (or `ATTESTATION_PRIVATE_KEY` and `USER_PRIVATE_KEY` through
  environment variables). User certificates are correctly calculated, signed from the user private
  keys and the attestation key.

### Changed

- Seed, RNG, application name and version are now fetched from the environment when Speculos starts
  then stored internally for further use, rather than fetched when needed during runtime. This
  avoids several Speculos instances from messing up with each other's environment variables.

## [0.4.1] - 2023-12-19

### Fixed

- CX: Fix AES implementation on NanoS

## [0.4.0] - 2023-12-04

### Fixed

- bolos/os_bip32.c: Improve syscall emulation

### Added

- API_LEVEL: Add support for API_LEVEL_14 for Ledger Stax

## [0.3.5] - 2023-11-10

### Fixed

- CX: Update AES implementation to be compatible with API levels >= 12

## [0.3.4] - 2023-11-07

### Features

- Implement cx_bn_gf2_n_mul()

### Miscellaneous Tasks

- Add missing `binutils-arm-none-eabi` package

### README

- Update Limitations section

## [0.3.3] - 2023-10-26

### Fixed

- Launcher: Fix missing RAM relocation emulation on NanoX, NanoSP and Stax

## [0.3.2] - 2023-09-28

### Fixed

- API: the API thread is asked to stop when Speculos exits

## [0.3.1] - 2023-09-28

### Fixed

- OCR: Prevent null dereference when expected font is not in ELF file

## [0.3.0] - 2023-09-11

### Added

- API_LEVEL: Add support for API_LEVEL_13 for corresponding device

## [0.2.10] - 2023-09-01

### Changed

- OCR: Apps using unified SDK don't use OCR anymore. Font info is parsed from .elf file.

## [0.2.9] - 2023-08-31

### Fixed

- Seproxyhal: default status_sent value upon app launch is unset.

## [0.2.8] - 2023-07-31

### Changed

- OCR: Change Stax OCR method. Don't use Tesseract anymore.
- CI: Remove CI job dependency to allow deployment if wanted

### Added

- API_LEVEL: Add support for API_LEVEL_12 for corresponding device

## [0.2.7] - 2023-06-30

### Fixed

- Seproxyhal: Fix SeProxyHal emulation

## [0.2.6] - 2023-06-26

### Fixed

- Seproxyhal: Fix SeProxyHal issue when on LNSP / LNX and HAVE_PRINTF is enabled

## [0.2.5] - 2023-06-21

### Added

- API: Add a ticker/ endpoint to allow control of the ticks sent to the app

### Fixed

- OCR: Fix OCR on NanoX and NanoSP based on API_LEVEL_5 and upper
- Seproxyhal: Fix SeProxyHal emulation to match real devices behavior

## [0.2.4] - 2023-06-13

### Changed

- OCR: Lazy evaluation of screenshot content, performance improvement on Stax

### Fixed

- OCR: screenshot publish is no longer desynchronized with event publish

## [0.2.3] - 2023-06-05

### Fixed

- svc: Fixed emulation of os_lib_call for latest SDK API levels

## [0.2.2] - 2023-06-01

### Changed

- docker: Add blst library to the docker image
- launcher: If Speculos is able to determine the location of the SVC_Call and SVC_cx_call symbols in
  the application elf, it will only try to patch `svc 1` inside the functions.

## [0.2.1] - 2023-05-30

### Fixed

- deployment: re-ordering pypi.org package automatic push in order to avoid incomplete deployments

## [0.2.0] - 2023-05-30

### Changed

- package: Version is not longer customly incremented, but inferred from tag then bundled into the
  package thanks to `setuptools_scm`

## [0.1.265] - 2023-05-12

## [0.1.0] - 2021-07-21

- First release of Speculos on PyPi
