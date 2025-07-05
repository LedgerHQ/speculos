#!/usr/bin/env python3

"""
Emulate the target app along the SE Proxy Hal server.
"""

import argparse
import binascii
import ctypes
import logging
import os
import signal
import socket
import sys
import threading
import time
from dataclasses import dataclass

from elftools.elf.elffile import ELFFile
from ledgered.binary import LedgerBinaryApp
from mnemonic import mnemonic

from .api import ApiRunner, EventsBroadcaster
from .mcu import apdu as apdu_server
from .mcu import automation, display, seproxyhal
from .mcu.automation_server import AutomationClient, AutomationServer
from .mcu.button_tcp import FakeButton
from .mcu.finger_tcp import FakeFinger
from .mcu.struct import DisplayArgs, ServerArgs
from .mcu.transport import TransportType
from .mcu.vnc import VNC
from .observer import BroadcastInterface
from .resources_importer import resources


@dataclass
class ElfInfo:
    text_offset: int = 0
    text_size: int = 0
    stack_addr: int = 0
    stack_size: int = 0
    stack_limit: int = 0
    stack_canary_addr: int = 0
    ram_addr: int = 0
    ram_size: int = 0
    text_addr: int = 0
    svc_call_addr: int = 0
    svc_cx_call_addr: int = 0
    fonts_addr: int = 0
    fonts_size: int = 0
    app_nvram_addr: int = 0
    app_nvram_size: int = 0
    shared_ram_addr: int = 0
    shared_ram_size: int = 0
    pic_init_addr: int = 0
    derivation_path: bytes = b""


BOLOS_TAG_DERIVEPATH = 0x04

DEFAULT_SEED = (
    "glory promote mansion idle axis finger extra february uncover one trip resource lawn turtle enact "
    "monster seven myth punch hobby comfort wild raise skin"
)

logger = logging.getLogger("speculos")

launcher_path = str(resources.files(__package__) / "resources" / "launcher")


def set_pdeath(sig):
    """Set the parent death signal of the calling process."""

    PR_SET_PDEATHSIG = 1
    if sys.platform.startswith("linux"):
        libc = ctypes.cdll.LoadLibrary("libc.so.6")
        libc.prctl(PR_SET_PDEATHSIG, sig)
    elif sys.platform == "darwin":
        libc = ctypes.cdll.LoadLibrary("libSystem.dylib")
        parent_pid = os.getppid()

        def monitor_parent():
            while True:
                try:
                    result = libc.kill(parent_pid, 0)
                    if result != 0:
                        libc.kill(os.getpid(), sig)
                        break
                except Exception:
                    libc.kill(os.getpid(), sig)
                    break
                time.sleep(1)

        monitor_thread = threading.Thread(target=monitor_parent, daemon=True)
        monitor_thread.start()


def get_flash_load_size(segments, text_seg):
    """
    Size to map from the start of the text segment: it also covers the segments
    laid out right after it in the file, at the same distance in memory (e.g. the
    .nvm_data of Rust apps).
    """
    size = text_seg["p_filesz"]
    for seg in segments:
        if seg["p_type"] != "PT_LOAD" or seg["p_filesz"] == 0:
            continue
        offset = seg["p_offset"] - text_seg["p_offset"]
        if offset > 0 and offset == seg["p_vaddr"] - text_seg["p_vaddr"]:
            size = max(size, offset + seg["p_filesz"])
    return size


def get_elf_infos(app_path, use_bagl, args):
    ei = ElfInfo()
    with open(app_path, "rb") as fp:
        elf = ELFFile(fp)
        text_section = elf.get_section_by_name(".text")
        for seg in elf.iter_segments():
            if seg["p_type"] != "PT_LOAD":
                continue
            if seg.section_in_segment(text_section):
                text_seg = seg
                break
        else:
            raise RuntimeError("No program header with text section!")
        symtab_section = elf.get_section_by_name(".symtab")
        bss_section = elf.get_section_by_name(".bss")
        ei.text_offset = text_seg["p_offset"]
        ei.text_size = get_flash_load_size(elf.iter_segments(), text_seg)
        ei.text_addr = text_section["sh_addr"]
        ei.stack_addr = bss_section["sh_addr"]
        sym_estack = symtab_section.get_symbol_by_name("_estack")
        if sym_estack is None:
            sym_estack = symtab_section.get_symbol_by_name("END_STACK")
        if sym_estack is None:
            logger.error("failed to find _estack/END_STACK symbol")
            sys.exit(1)
        estack = sym_estack[0]["st_value"]
        # Lowest address the stack may reach: the end of the app globals, canary included
        sym_canary = symtab_section.get_symbol_by_name("app_stack_canary")
        sym_ebss = symtab_section.get_symbol_by_name("_ebss")
        if sym_canary is not None:
            ei.stack_canary_addr = sym_canary[0]["st_value"]
            ei.stack_limit = ei.stack_canary_addr + 4
        elif sym_ebss is not None:
            ei.stack_limit = sym_ebss[0]["st_value"]
        else:
            ei.stack_limit = ei.stack_addr

        # Look for the symbols SVC_Call and SVC_cx_call
        # if they are found, save their addresses to patch them to replace the SYSCALL later
        svc_call_symbol = symtab_section.get_symbol_by_name("SVC_Call")
        if svc_call_symbol is not None:
            ei.svc_call_addr = svc_call_symbol[0]["st_value"] & (~1)
        svc_cx_call_symbol = symtab_section.get_symbol_by_name("SVC_cx_call")
        if svc_cx_call_symbol is not None:
            ei.svc_cx_call_addr = svc_cx_call_symbol[0]["st_value"] & (~1)
        # Check where are located fonts in .elf file (LNX/LNS+ with BAGL only)
        # (on apps using NBGL, fonts are loaded from a known location: STAX_FONTS_ARRAY_ADDR,
        #  FLEX_FONTS_ARRAY_ADDR, NANOX_FONTS_ARRAY_ADDR or NANOSP_FONTS_ARRAY_ADDR)
        bagl_fonts_symbol = symtab_section.get_symbol_by_name("C_bagl_fonts")
        if bagl_fonts_symbol is not None:
            ei.fonts_addr = bagl_fonts_symbol[0]["st_value"]
            ei.fonts_size = bagl_fonts_symbol[0]["st_size"]
            logger.info(
                f"Found C_bagl_fonts in app {os.path.basename(app_path)} at 0x{ei.fonts_addr:X} ({ei.fonts_size} bytes)\n"
            )
        elif use_bagl:
            logger.info("Disabling OCR.")

        # App NVRAM handling
        if elf.get_section_by_name(".nvm_data") is not None:
            # This is a Rust app
            if args.load_nvram or args.save_nvram:
                logger.error("NVRAM data save and load functionality is not yet implemented for Rust apps.")
                sys.exit(1)
        else:
            # This is a C app
            nvram_data_symbol = symtab_section.get_symbol_by_name("_nvram_data")
            # _envram for applications built with old SDK version
            envram_data_symbol = symtab_section.get_symbol_by_name("_envram_data") or symtab_section.get_symbol_by_name("_envram")
            if nvram_data_symbol is not None and envram_data_symbol is not None:
                ei.app_nvram_addr = nvram_data_symbol[0]["st_value"]
                ei.app_nvram_size = envram_data_symbol[0]["st_value"] - nvram_data_symbol[0]["st_value"]
            else:
                logger.info("The application does not use NVRAM.")

        supp_ram_section = elf.get_section_by_name(".rfbss")
        ei.ram_addr, ei.ram_size = (
            (supp_ram_section["sh_addr"], supp_ram_section["sh_size"]) if supp_ram_section is not None else (0, 0)
        )

        # look at install_parameters
        install_parameters = symtab_section.get_symbol_by_name("install_parameters")
        if install_parameters is not None:
            sym_addr = install_parameters[0]["st_value"]
            sym_size = install_parameters[0]["st_size"]
            # 2. Get section containing the symbol
            sec_offset_in_file = text_section["sh_offset"]
            sec_addr_in_memory = text_section["sh_addr"]

            # 3. Compute offset of symbol in ELF
            file_offset = sec_offset_in_file + (sym_addr - sec_addr_in_memory)
            # 4. Read bytes
            fp.seek(file_offset)
            data = fp.read(sym_size)
            # 5. Parse TLVs to find APP_FLAGS one
            offset = 0
            while offset < sym_size:
                tag = data[offset]
                offset += 1
                len = data[offset]
                offset += 1
                if len == 0x81:
                    len = data[offset]
                    offset += 1
                elif len == 0x82:
                    len = int.from_bytes(data[offset : offset + 2], "big")
                    offset += 2
                if tag == BOLOS_TAG_DERIVEPATH:
                    ei.derivation_path = data[offset : offset + len]
                offset += len

    ei.stack_size = estack - ei.stack_addr
    return ei


def get_sharedlib_infos(app_path, apiLevel):
    ei = ElfInfo()
    with open(app_path, "rb") as fp:
        elf = ELFFile(fp)
        text_section = elf.get_section_by_name(".text")
        # The name of the section is shram, starting at API Level 23
        if apiLevel is None or int(apiLevel) < 23:
            sharedram_section = elf.get_section_by_name(".cxram")
        else:
            sharedram_section = elf.get_section_by_name(".shram")
        ei.text_offset = text_section["sh_offset"]
        ei.text_size = text_section["sh_size"]
        ei.text_addr = text_section["sh_addr"]
        ei.shared_ram_addr = sharedram_section["sh_addr"]
        ei.shared_ram_size = sharedram_section["sh_size"]
        # Look for the symbols SVC_Call and SVC_cx_call
        # if they are found, save their addresses to patch them to replace the SYSCALL later
        symtab_section = elf.get_section_by_name(".symtab")
        if symtab_section is not None:
            svc_call_symbol = symtab_section.get_symbol_by_name("SVC_Call")
            if svc_call_symbol is not None:
                ei.svc_call_addr = svc_call_symbol[0]["st_value"] & (~1)
            svc_cx_call_symbol = symtab_section.get_symbol_by_name("SVC_cx_call")
            if svc_cx_call_symbol is not None:
                ei.svc_cx_call_addr = svc_cx_call_symbol[0]["st_value"] & (~1)
        # At API Level 23, fonts are stored in shared elf, in C_nbgl_fonts variable
        if apiLevel is not None and int(apiLevel) >= 23:
            symtab = elf.get_section_by_name(".symtab")
            nbgl_fonts_symbol = symtab.get_symbol_by_name("C_nbgl_fonts")
            if nbgl_fonts_symbol is not None:
                ei.fonts_addr = nbgl_fonts_symbol[0]["st_value"]
                ei.fonts_size = nbgl_fonts_symbol[0]["st_size"]
                logger.info(
                    f"Found C_nbgl_fonts in sharedlib {os.path.basename(app_path)} "
                    f"at 0x{ei.fonts_addr:X} ({ei.fonts_size} bytes)\n"
                )
            else:
                logger.info("Disabling OCR.")
            # At API Level >= 23, a function called pic_init() needs to be retrieved
            pic_init_symbol = symtab.get_symbol_by_name("pic_init")
            if pic_init_symbol is not None:
                ei.pic_init_addr = pic_init_symbol[0]["st_value"]

    return ei


def run_qemu(s1: socket.socket, s2: socket.socket, args: argparse.Namespace) -> int:
    argv = ["qemu-arm-static"]

    if args.debug:
        argv += ["-g", "1234", "-singlestep"]

    argv += [launcher_path]

    if args.trace:
        argv += ["-t"]

    argv += ["-m", args.model]

    argv += ["-a", str(args.apiLevel)]

    if args.pki_prod:
        argv += ["-p"]

    fonts_addr = 0
    fonts_size = 0

    # load shared lib only if available for the specified api level
    if int(args.apiLevel) < 23:
        sharedlib_filepath = f"cxlib/{args.model}-api-level-cx-{args.apiLevel}.elf"
    else:
        sharedlib_filepath = f"sharedlib/{args.model}-api-level-shared-{args.apiLevel}.elf"
    sharedlib = str(resources.files(__package__) / sharedlib_filepath)
    if os.path.exists(sharedlib):
        sharedlib_ei = get_sharedlib_infos(sharedlib, args.apiLevel)
        sharedlib_args = f"{sharedlib}:{sharedlib_ei.text_offset:#x}"
        sharedlib_args += f":{sharedlib_ei.text_size:#x}"
        sharedlib_args += f":{sharedlib_ei.text_addr:#x}"
        sharedlib_args += f":{sharedlib_ei.shared_ram_size:#x}"
        sharedlib_args += f":{sharedlib_ei.shared_ram_addr:#x}"
        sharedlib_args += f":{sharedlib_ei.pic_init_addr:#x}"
        sharedlib_args += f":{sharedlib_ei.svc_call_addr:#x}"
        sharedlib_args += f":{sharedlib_ei.svc_cx_call_addr:#x}"
        argv += ["-c", sharedlib_args]
        fonts_addr = sharedlib_ei.fonts_addr
        fonts_size = sharedlib_ei.fonts_size
    else:
        sharedlib_ei = None
        logger.warn(f"Shared lib {sharedlib_filepath} not found")

    only_bagl = True
    # 'bagl' is the default value of the binary.sections.sdk_graphics. We need to
    # manage the cases where it is NOT 'bagl' but the section does not exists yet
    if args.model in ["stax", "flex"]:
        only_bagl = False

    extra_ram = ""
    app_path = getattr(args, "app.elf")
    for lib in [f"main:{app_path}", *args.library]:
        name, lib_path = lib.split(":")
        binary = LedgerBinaryApp(lib_path)
        use_bagl = binary.sections.sdk_graphics == "bagl"
        if not use_bagl:
            only_bagl = False
        ei = get_elf_infos(lib_path, use_bagl, args)

        # If the application has been linked with 'C_bagl_fonts' symbol,
        # then use the fonts in the .ELF file (except for touch devices).
        if ei.fonts_addr != 0 and args.model not in ["stax", "flex"]:
            fonts_addr = ei.fonts_addr
            fonts_size = ei.fonts_size
        elif sharedlib_ei and sharedlib_ei.fonts_addr != 0 and not use_bagl:
            fonts_addr = sharedlib_ei.fonts_addr
            fonts_size = sharedlib_ei.fonts_size
        else:
            fonts_addr = 0
            fonts_size = 0
        # Since binaries loaded as libs could also declare extra RAM page(s), collect them all
        if (ei.ram_addr, ei.ram_size) != (0, 0):
            arg = f"{ei.ram_addr:#x}:{ei.ram_size:#x}"
            if extra_ram and arg != extra_ram:
                logger.error("different extra RAM pages for main app and/or libraries!")
                sys.exit(1)
            extra_ram = arg
        lib_arg = f"{name}:{lib_path}:{ei.text_offset:#x}:{ei.text_size:#x}"
        lib_arg += f":{ei.stack_addr:#x}:{ei.stack_size:#x}"
        lib_arg += f":{ei.stack_limit:#x}:{ei.stack_canary_addr:#x}:{ei.svc_call_addr:#x}"
        lib_arg += f":{ei.svc_cx_call_addr:#x}:{ei.text_addr:#x}"
        lib_arg += f":{fonts_addr:#x}:{fonts_size:#x}"
        lib_arg += f":{ei.app_nvram_addr:#x}:{ei.app_nvram_size:#x}"
        lib_arg += f":{1 if args.load_nvram else 0}"
        lib_arg += f":{1 if args.save_nvram else 0}"
        lib_arg += f":{1 if not use_bagl else 0}"
        if len(ei.derivation_path) > 0:
            lib_arg += f":{ei.derivation_path.hex()}"
        else:
            # if no derivationèpath found in binary, use 0 to indicate to launcher that it's not valid
            lib_arg += ":0"
        argv.append(lib_arg)

    # for NBGL apps, fonts binary file is mandatory before API Level 23
    if not only_bagl and int(args.apiLevel) < 23:
        fonts_filepath = f"fonts/{args.model}-fonts-{args.apiLevel}.bin"
        fonts = str(resources.files(__package__) / fonts_filepath)
        if os.path.exists(fonts):
            argv += ["-f", fonts]
        else:
            logger.error(f"Fonts {fonts_filepath} not found")
            sys.exit(1)
    # retrieve app_flags from a dedicated section in app.elf
    binary = LedgerBinaryApp(app_path)
    app_flags = binary.sections.app_flags
    if app_flags is None:
        # if not found in app.elf, everything is allowed (old binaries)
        app_flags = 0xFFFFFFFFFF
    else:
        app_flags = int(app_flags, 16)
    argv += ["-l", str(app_flags)]
    if args.stack_guard:
        argv += ["-G"]

    pid = os.fork()
    if pid != 0:
        return pid

    # ensure qemu is killed when this Python script exits
    set_pdeath(signal.SIGTERM)

    s2.close()

    # replace stdin with the socket
    os.dup2(s1.fileno(), sys.stdin.fileno())

    # handle both BIP39 mnemonics and hex seeds
    if args.seed.startswith("hex:"):
        seed = bytes.fromhex(args.seed[4:])
    else:
        seed = mnemonic.Mnemonic.to_seed(args.seed)

    os.environ["SPECULOS_SEED"] = binascii.hexlify(seed).decode("ascii")

    if args.deterministic_rng:
        os.environ["RNG_SEED"] = args.deterministic_rng

    if args.user_private_key:
        os.environ["USER_PRIVATE_KEY"] = args.user_private_key
    if args.attestation_key:
        os.environ["ATTESTATION_PRIVATE_KEY"] = args.attestation_key

    logger.debug(f"executing qemu: {argv}")
    try:
        os.execvp(argv[0], argv)  # noqa: S606
    except FileNotFoundError:
        logger.error(f'failed to execute qemu: "{argv[0]}" not found')
        sys.exit(1)
    sys.exit(0)


def setup_logging(args):
    if not args.verbose:
        # Remove Werkzeug logger
        log = logging.getLogger("werkzeug")
        log.disabled = True
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

    for arg in args.log_level:
        if ":" not in arg:
            logger.error(f"invalid --log argument {arg}")
            sys.exit(1)
        name, level = arg.split(":", 1)
        given_logger = logging.getLogger(name)
        try:
            given_logger.setLevel(level)
        except ValueError as e:
            logger.error(f"invalid --log argument: {e}")
            sys.exit(1)


def main(prog=None) -> int:

    parser = argparse.ArgumentParser(description="Emulate Ledger Nano S+, X, Stax, Flex, Apex+ apps.")
    parser.add_argument("app.elf", type=str, help="application path")
    parser.add_argument(
        "--automation",
        type=str,
        help='Load a JSON document automating actions (prefix with "file:" to specify a path',
    )
    parser.add_argument(
        "--color",
        default="MATTE_BLACK",
        choices=list(display.COLORS.keys()),
        help="Nano color",
    )
    parser.add_argument("-d", "--debug", action="store_true", help="Wait gdb connection to port 1234")
    parser.add_argument(
        "--deterministic-rng",
        default="",
        help="Seed the rng with a given value to produce deterministic randomness",
    )
    parser.add_argument(
        "--user-private-key",
        default="",
        help="32B in hex format, will be used as the user private keys",
    )
    parser.add_argument(
        "--attestation-key",
        default="",
        help="32B in hex format, will be used as the private attestation key",
    )
    parser.add_argument("-a", "--apiLevel", type=str, help="Api level")
    parser.add_argument(
        "-l",
        "--library",
        default=[],
        action="append",
        help="Additional library (eg. "
        "Bitcoin:app/btc.elf) which can be called through os_lib_call"
        "You can also only pass the lib elf path if the lib name is included in the metadata",
    )
    parser.add_argument(
        "--log-level",
        default=[],
        action="append",
        help="Configure the logger levels (eg. usb:DEBUG), can be specified multiple times",
    )
    parser.add_argument("-m", "--model", choices=list(display.MODELS.keys()))
    parser.add_argument(
        "-s",
        "--seed",
        default=DEFAULT_SEED,
        help='BIP39 mnemonic or hex seed. Default to mnemonic: to use a hex seed, prefix it with "hex:"',
    )
    parser.add_argument("-t", "--trace", action="store_true", help="Trace syscalls")
    parser.add_argument(
        "--stack-guard",
        action="store_true",
        help="Place a guard page below the app stack, to stop at the instruction that overflows it "
        "(stack addresses differ from the device)",
    )
    parser.add_argument(
        "-u",
        "--usb",
        default="hid",
        help="Configure the USB transport protocol, either HID (default) or U2F (DEPRECATED, use `--transport` instead)",
    )
    parser.add_argument(
        "-T",
        "--transport",
        default=None,
        choices=("HID", "U2F", "NFC"),
        help="Configure the transport protocol: HID (default), U2F or NFC.",
    )
    parser.add_argument(
        "-p",
        "--pki-prod",
        action="store_true",
        help="Use production public key for PKI",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Increase verbosity")
    parser.add_argument("-S", "--sound", action="store_true", help="Activate Tune playing (--display qt only)")

    group = parser.add_argument_group("network arguments")
    group.add_argument("--apdu-port", default=9999, type=int, help="ApduServer TCP port")
    group.add_argument(
        "--api-port",
        default=5000,
        type=int,
        help="Set the REST API TCP port (0 disables it)",
    )
    group.add_argument(
        "--automation-port",
        type=int,
        help="Forward text displayed on the screen to TCP clients",
    )
    group.add_argument("--vnc-port", type=int, help="Start a VNC server on the specified port")
    group.add_argument(
        "--vnc-password",
        type=str,
        help="VNC plain-text password (required for MacOS Screen Sharing)",
    )
    group.add_argument(
        "--button-port",
        type=int,
        help="Spawn a TCP server on the specified port to receive button press (lLrR)",
    )
    group.add_argument(
        "--finger-port",
        type=int,
        help="Spawn a TCP server on the specified port to receive finger touch (x,y,pressed)+",
    )

    group = parser.add_argument_group(
        "display arguments",
        "These arguments might only apply to one of the display method.",
    )
    group.add_argument("--display", default="qt", choices=["headless", "qt", "text"])
    group.add_argument(
        "--ontop",
        action="store_true",
        help="The window stays on top of all other windows",
    )
    group.add_argument(
        "--xy",
        action="store",
        help='Window position in "XxY" format (eg. "--xy 30x100").',
    )
    group.add_argument(
        "--keymap",
        action="store",
        help="Text UI keymap in the form of a string (e.g. 'was' => 'w' for "
        "left button, 'a' right, 's' both). Default: arrow keys",
    )
    group.add_argument(
        "--progressive",
        action="store_true",
        help="Enable step-by-step rendering of graphical elements",
    )
    group.add_argument("--zoom", help="Display pixel size.", type=int, choices=range(1, 11))
    group.add_argument(
        "--load-nvram",
        action="store_true",
        help="Preload app NVRAM data from file beforehand",
    )
    group.add_argument("--save-nvram", action="store_true", help="Save app NVRAM data to file")

    if prog:
        parser.prog = prog
    args = parser.parse_args()

    if args.model:
        args.model = args.model.lower()

    # Initialize root logging level and handlers and module specific level if requested in command line
    setup_logging(args)

    # Init model and api_level if not specified from app elf metadata
    app_path = getattr(args, "app.elf")
    binary = LedgerBinaryApp(app_path)
    if not args.model:
        if binary.sections.target is None:
            logger.error("Device model not detected from elf. Then it must be specified")
            sys.exit(1)
        args.model = "nanosp" if binary.sections.target == "nanos2" else binary.sections.target
        logger.warning(f"Device model detected from metadata: {args.model}")

    if not args.apiLevel:
        if binary.sections.api_level is not None:
            args.apiLevel = binary.sections.api_level
            logger.warning(f"Api level detected from metadata: {args.apiLevel}")

    # Check args.apiLevel, 0 is an invalid value
    if args.apiLevel == "0":
        logger.error(f"Invalid api_level {args.apiLevel}")
        sys.exit(1)

    # Set SPECULOS_DETECTED_APPNAME env variable for proper emulation.
    # See sys_os_registry_get_current_app_tag() for corresponding usage.
    app_name = binary.sections.app_name
    app_version = binary.sections.app_version
    if app_name and app_version:
        os.environ["SPECULOS_DETECTED_APPNAME"] = f"{app_name}:{app_version}"

    # Retrieve lib app_name if available and check it against argument now optional
    libs = []
    for lib_arg in args.library:
        if ":" in lib_arg:
            lib_name, lib_path = lib_arg.split(":")
        else:
            lib_name = None
            lib_path = lib_arg

        elf_lib_name = LedgerBinaryApp(lib_path).sections.app_name

        if lib_name is None:
            if elf_lib_name is None:
                logger.error("Lib name not detected from elf. Then it must be specified")
                sys.exit(1)
            else:
                logger.warning(f"Lib name detected from metadata: {elf_lib_name}")
                lib_name = elf_lib_name
        else:
            if elf_lib_name is not None and elf_lib_name != lib_name:
                logger.error(f"Invalid lib name in {lib_path} ({elf_lib_name} vs {lib_name})")
                sys.exit(1)

        libs.append(f"{lib_name}:{lib_path}")
    args.library = libs

    # Check model and api_level against all lib elf metadata
    for path in [app_path] + [x.split(":")[1] for x in args.library]:
        binary = LedgerBinaryApp(path)

        elf_model = ("nanosp" if binary.sections.target == "nanos2" else binary.sections.target) or args.model
        if args.model != elf_model:
            logger.error(f"Invalid model in {path} ({elf_model} vs {args.model})")
            sys.exit(1)

        elf_api_level = binary.sections.api_level or "0"
        # Check args.apiLevel against elf api level. If elf api level == 0 (SDK master
        # reserved value) ignore it.
        if elf_api_level != "0" and args.apiLevel != elf_api_level:
            logger.error(f"Invalid api_level in {path} ({elf_api_level} vs {args.apiLevel})")
            sys.exit(1)

    rendering = seproxyhal.RENDER_METHOD.FLUSHED
    if args.progressive:
        rendering = seproxyhal.RENDER_METHOD.PROGRESSIVE

    if args.display == "text" and args.model not in ["nanox", "nanosp"]:
        logger.error(f"unsupported model '{args.model}' with argument --display text")
        sys.exit(1)

    if args.ontop and args.display != "qt":
        logger.error("--ontop can only be used with --display qt")
        sys.exit(1)

    if args.xy and args.display != "qt":
        logger.error("--xy can only be used with --display qt")
        sys.exit(1)

    if args.zoom and args.display != "qt":
        logger.error("--zoom can only be used with --display qt")
        sys.exit(1)

    if args.sound and args.display != "qt":
        logger.error("--sound can only be used with --display qt")
        sys.exit(1)

    if args.keymap and args.display != "text":
        logger.error("--keymap can only be used with --display text")
        sys.exit(1)

    if args.vnc_password and not args.vnc_port:
        logger.error("--vnc-password can only be used with --vnc-port")
        sys.exit(1)

    screen_notifier_cls: type[display.DisplayNotifier]
    if args.display == "text":
        from .mcu.screen_text import TextScreenNotifier as screen_notifier_cls
    elif args.display == "headless":
        from .mcu.headless import HeadlessNotifier as screen_notifier_cls
    else:
        from .mcu.screen import QtScreenNotifier as screen_notifier_cls

    api_enabled = args.api_port != 0

    automation_path: automation.Automation | None = None
    if args.automation:
        # TODO: remove this condition and all associated code in next major version
        logger.warning("--automation is deprecated, please use the REST API instead")
        automation_path = automation.Automation(args.automation)

    automation_server: BroadcastInterface | None = None
    if args.automation_port:
        # TODO: remove this condition and all associated code in next major version
        logger.warning("--automation-port is deprecated, please use the REST API instead")
        if api_enabled:
            logger.warning("--automation-port is incompatible with the API server, disabling the latter")
            api_enabled = False
        automation_server = AutomationServer(("0.0.0.0", args.automation_port), AutomationClient)  # noqa: S104
        automation_thread = threading.Thread(target=automation_server.serve_forever, daemon=True)
        automation_thread.start()

    if api_enabled:
        automation_server = EventsBroadcaster()

    s1, s2 = socket.socketpair()

    qemu_pid = run_qemu(s1, s2, args)
    s1.close()

    # The `--transport` argument takes precedence over `--usb`
    if args.transport is not None:
        transport_type = TransportType[args.transport]
    else:
        transport_type = TransportType[args.usb.upper()]

    apdu = apdu_server.ApduServer(host="0.0.0.0", port=args.apdu_port)  # noqa: S104
    seph = seproxyhal.SeProxyHal(
        s2,
        args.model,
        automation_path,
        automation_server,
        transport_type,
        args.verbose,
        args.sound,
    )

    button = None
    if args.button_port:
        logger.warning("--button-port is deprecated, please use the REST API instead")
        button = FakeButton(args.button_port)

    finger = None
    if args.finger_port:
        logger.warning("--finger-port is deprecated, please use the REST API instead")
        finger = FakeFinger(args.finger_port)

    vnc = None
    if args.vnc_port:
        screen_size = display.MODELS[args.model].screen_size
        vnc = VNC(args.vnc_port, screen_size, args.vnc_password)

    zoom = args.zoom
    if zoom is None:
        default_zoom = {"nanox": 2, "nanosp": 2, "stax": 1, "flex": 1, "apex_p": 1}
        zoom = default_zoom.get(args.model)

    x, y = None, None
    if args.xy:
        x, y = (int(i) for i in args.xy.split("x"))

    apirun: ApiRunner | None = None
    if api_enabled:
        apirun = ApiRunner(args.api_port)

    display_args = DisplayArgs(args.color, args.model, args.ontop, rendering, args.keymap, zoom, x, y)
    server_args = ServerArgs(apdu, apirun, button, finger, seph, vnc)
    screen_notifier = screen_notifier_cls(display_args, server_args)

    if apirun is not None:
        if automation_server is None:
            raise AssertionError("Automation server is not initialized")
        apirun.start_server_thread(screen_notifier, seph, automation_server)

    try:
        screen_notifier.run()
    except BaseException:
        # Will deal with exception triggered in the ScreenNotifier, including
        # KeyboardInterrupt (if not Qt display, else it will segfault)
        logger.exception("An error occurred")
        logger.critical("Stopping Speculos")
    finally:
        if apirun is not None:
            apirun.stop()

        s2.close()
        _, status = os.waitpid(qemu_pid, 0)
        qemu_exit_status = os.WEXITSTATUS(status)
        sys.exit(qemu_exit_status)
