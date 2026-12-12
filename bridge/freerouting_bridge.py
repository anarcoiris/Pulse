"""
freerouting_bridge.py
=====================
FreeRouting Integration Bridge for PulseLab EDA Platform.

Provides:
- Specctra DSN export from KiCad PCB (`kicad-cli pcb export dsn`).
- Headless execution runner for FreeRouting auto-router engine (`freerouting.jar` or `freerouting` binary).
- Specctra SES import and trace back-annotation into KiCad PCB (`kicad-cli pcb import ses`).
"""
import os
import shutil
import subprocess
import time
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, Dict, Any

@dataclass
class FreeRoutingResult:
    success: bool
    dsn_path: Path
    ses_path: Optional[Path] = None
    output_pcb_path: Optional[Path] = None
    message: str = ""
    exit_code: int = 0

class FreeRoutingBridge:
    def __init__(self, freerouting_jar_path: Optional[str] = None):
        """
        Initializes FreeRouting Bridge. Detects 'freerouting.exe' in AppData/Local,
        PATH, or custom JAR/executable path.
        """
        self.jar_path = freerouting_jar_path or os.environ.get("FREEROUTING_JAR", "") or os.environ.get("FREEROUTING_EXE", "")
        self.exe_path = self._discover_freerouting()

    def _discover_freerouting(self) -> Optional[Path]:
        # 1. Custom specified path
        if self.jar_path:
            p = Path(self.jar_path).resolve()
            if p.exists():
                return p

        # 2. Check AppData Local on Windows (prioritize bundled freerouting.exe)
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        candidates = []
        if local_app_data:
            candidates.append(Path(local_app_data) / "freerouting" / "freerouting.exe")
            candidates.append(Path(local_app_data) / "freerouting" / "app" / "freerouting-executable.jar")
        candidates.extend([
            Path.home() / "AppData" / "Local" / "freerouting" / "freerouting.exe",
            Path.home() / "AppData" / "Local" / "freerouting" / "app" / "freerouting-executable.jar",
            Path.home() / ".local" / "bin" / "freerouting",
            Path("/usr/local/bin/freerouting"),
            Path("/usr/bin/freerouting")
        ])

        for c in candidates:
            if c.exists():
                return c

        # 3. Check system PATH
        which_fr = shutil.which("freerouting") or shutil.which("freerouting.exe")
        if which_fr:
            return Path(which_fr)

        return None

    def _get_kicad_python(self) -> Optional[Path]:
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            Path(local_app_data) / "Programs" / "KiCad" / "10.0" / "bin" / "python.exe",
            Path("C:/Program Files/KiCad/10.0/bin/python.exe"),
            Path("C:/Program Files/KiCad/9.0/bin/python.exe"),
            Path("C:/Program Files/KiCad/8.0/bin/python.exe"),
            Path.home() / "AppData" / "Local" / "Programs" / "KiCad" / "10.0" / "bin" / "python.exe"
        ]
        for c in candidates:
            if c.exists():
                return c
        return None

    def export_dsn(self, pcb_path: Path, dsn_path: Optional[Path] = None) -> Path:
        """
        Exports a KiCad PCB file to Specctra DSN format using pcbnew API.
        """
        pcb_path = Path(pcb_path).resolve()
        if not pcb_path.exists():
            raise FileNotFoundError(f"KiCad PCB file not found: {pcb_path}")

        if dsn_path is None:
            dsn_path = pcb_path.with_suffix(".dsn")
        else:
            dsn_path = Path(dsn_path).resolve()

        # 1. Try KiCad Python pcbnew native export
        k_py = self._get_kicad_python()
        if k_py:
            cmd = [str(k_py), "-c", f"import pcbnew; b = pcbnew.LoadBoard(r'{pcb_path}'); pcbnew.ExportSpecctraDSN(b, r'{dsn_path}')"]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if dsn_path.exists():
                return dsn_path

        # 2. Fallback to direct import if running under KiCad Python
        try:
            import pcbnew
            b = pcbnew.LoadBoard(str(pcb_path))
            if pcbnew.ExportSpecctraDSN(b, str(dsn_path)) and dsn_path.exists():
                return dsn_path
        except Exception:
            pass

        raise RuntimeError(f"Specctra DSN export failed for {pcb_path}")

    def generate_rules_file(
        self,
        dsn_path: Path,
        net_classes: Optional[Dict[str, Any]] = None,
        default_trace_width: float = 0.20,
        clearance: float = 0.15,
        rules_path: Optional[Path] = None,
    ) -> Path:
        """
        Generates a Specctra .rules file synchronized with KiCad design rules & net classes.
        Units in .rules are in micrometers (um).
        """
        dsn_path = Path(dsn_path).resolve()
        if rules_path is None:
            rules_path = dsn_path.with_suffix(".rules")
        else:
            rules_path = Path(rules_path).resolve()

        net_classes = net_classes or {}
        def_w_um = default_trace_width * 1000.0
        def_cl_um = clearance * 1000.0

        lines = [
            f"(rules PCB {dsn_path.stem}",
            "  (snap_angle",
            "    fortyfive_degree",
            "  )",
            "  (rule",
            f"    (width {def_w_um:.1f})",
            f"    (clearance {def_cl_um:.1f})",
            "    (clearance 100.0 (type smd_to_turn_gap))",
            "    (clearance 50.0 (type smd))",
            "    (clearance 350.0 (type \"board_edge\"))",
            "  )",
            "  (padstack \"Via[0-1]_600:300_um\"",
            "    (shape",
            "      (circle F.Cu 600.0 0.0 0.0)",
            "    )",
            "    (shape",
            "      (circle B.Cu 600.0 0.0 0.0)",
            "    )",
            "    (attach off)",
            "  )",
            "  (padstack \"Via[0-1]_800:400_um\"",
            "    (shape",
            "      (circle F.Cu 800.0 0.0 0.0)",
            "    )",
            "    (shape",
            "      (circle B.Cu 800.0 0.0 0.0)",
            "    )",
            "    (attach off)",
            "  )",
            "  (via",
            "    \"Via[0-1]_600:300_um\" \"Via[0-1]_600:300_um\" default",
            "  )",
            "  (via",
            "    \"Via[0-1]_800:400_um\" \"Via[0-1]_800:400_um\" default",
            "  )",
            "  (via_rule",
            "    default \"Via[0-1]_600:300_um\"",
            "  )",
            "  (via_rule",
            "    power \"Via[0-1]_800:400_um\"",
            "  )",
        ]

        # Extract assigned nets per class
        assigned_nets = set()
        for cls_name, cls_data in net_classes.items():
            if cls_name.lower() in ("default", "default netclass"):
                continue
            nets = cls_data.get("nets", [])
            if not nets:
                continue
            width_mm = float(cls_data.get("width", default_trace_width))
            width_um = width_mm * 1000.0
            is_pwr = "power" in cls_name.lower() or "pwr" in cls_name.lower()
            via_r = "power" if is_pwr else "default"
            
            lines.append(f"  (class {cls_name}")
            quoted_nets = " ".join(f'"{n}"' for n in nets)
            lines.append(f"    {quoted_nets}")
            lines.append(f"    (clearance_class default)")
            lines.append(f"    (via_rule {via_r})")
            lines.append("    (rule")
            lines.append(f"      (width {width_um:.1f})")
            lines.append("    )")
            lines.append("    (circuit")
            lines.append("      (use_layer F.Cu B.Cu)")
            lines.append("    )")
            lines.append("  )")
            assigned_nets.update(nets)

        # Default class with fallback
        lines.append("  (class default")
        lines.append("    (clearance_class default)")
        lines.append("    (via_rule default)")
        lines.append("    (rule")
        lines.append(f"      (width {def_w_um:.1f})")
        lines.append("    )")
        lines.append("    (circuit")
        lines.append("      (use_layer F.Cu B.Cu)")
        lines.append("    )")
        lines.append("  )")
        lines.append(")")

        rules_path.write_text("\n".join(lines), encoding="utf-8")
        return rules_path

    @staticmethod
    def sanitize_ses(ses_path: Path) -> Path:
        """
        Sanitizes Specctra SES file to prevent KiCad ImportSpecctraSES parser crash.
        KiCad's specctra.cpp throws IO_ERROR if a (component ...) block lacks a component name,
        which FreeRouting generates when footprints have empty names.
        """
        ses_path = Path(ses_path).resolve()
        if not ses_path.exists():
            return ses_path
        try:
            content = ses_path.read_text(encoding="utf-8", errors="ignore")
            # Replace empty component declaration:
            # (component \n (place "ref" ...)) -> (component "ref_comp"\n (place "ref" ...))
            cleaned = re.sub(
                r'\(component\s*\n\s*\(place\s+"([^"]+)"',
                r'(component "\1_comp"\n      (place "\1"',
                content
            )
            if cleaned != content:
                ses_path.write_text(cleaned, encoding="utf-8")
        except Exception:
            pass
        return ses_path

    def run_freerouting(
        self,
        dsn_path: Path,
        output_ses_path: Optional[Path] = None,
        rules_path: Optional[Path] = None,
        timeout_sec: int = 180,
        max_passes: int = 15,
        threads: int = 1,
        poll_interval: float = 2.0
    ) -> FreeRoutingResult:
        """
        Runs FreeRouting auto-router engine on input DSN file with active SES file polling.
        Instead of blocking on the FreeRouting process exit (which often hangs due to JavaFX keepalive
        on Windows), this polls for the output .ses file, verifies write completion and stability,
        then gracefully terminates the process.
        """
        dsn_path = Path(dsn_path).resolve()
        if not dsn_path.exists():
            return FreeRoutingResult(
                success=False,
                dsn_path=dsn_path,
                message=f"DSN file not found: {dsn_path}",
                exit_code=1
            )

        if output_ses_path is None:
            output_ses_path = dsn_path.with_suffix(".ses")
        else:
            output_ses_path = Path(output_ses_path).resolve()

        # Clean prior SES file to avoid reading stale artifacts
        if output_ses_path.exists():
            try:
                output_ses_path.unlink()
            except Exception:
                pass

        if rules_path is None:
            sibling_rules = dsn_path.with_suffix(".rules")
            if sibling_rules.exists():
                rules_path = sibling_rules
        else:
            rules_path = Path(rules_path).resolve()

        # Check for executable or java / jar execution
        exe = self._discover_freerouting()
        java_cmd = shutil.which("java")

        extra_args = []
        if rules_path and rules_path.exists():
            extra_args.extend(["-dr", str(rules_path)])

        if exe and exe.suffix.lower() == ".exe":
            cmd = [str(exe), "-de", str(dsn_path), "-do", str(output_ses_path), "-mt", str(threads), "-mp", str(max_passes)] + extra_args
        elif exe and exe.suffix.lower() == ".jar" and java_cmd:
            cmd = [java_cmd, "-jar", str(exe), "-de", str(dsn_path), "-do", str(output_ses_path), "-mt", str(threads), "-mp", str(max_passes)] + extra_args
        elif exe and not exe.suffix: # linux/macos binary
            cmd = [str(exe), "-de", str(dsn_path), "-do", str(output_ses_path), "-mt", str(threads), "-mp", str(max_passes)] + extra_args
        elif self.jar_path and Path(self.jar_path).exists() and java_cmd:
            cmd = [java_cmd, "-jar", self.jar_path, "-de", str(dsn_path), "-do", str(output_ses_path), "-mt", str(threads), "-mp", str(max_passes)] + extra_args
        else:
            return FreeRoutingResult(
                success=False,
                dsn_path=dsn_path,
                message="FreeRouting engine binary/JAR not found in system environment",
                exit_code=127
            )

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace"
            )

            start_time = time.time()
            ses_ready = False
            last_size = -1
            stable_count = 0

            while time.time() - start_time < timeout_sec:
                time.sleep(poll_interval)
                elapsed = time.time() - start_time

                # Check if SES file exists and is stabilizing
                if output_ses_path.exists():
                    try:
                        current_size = output_ses_path.stat().st_size
                    except OSError:
                        current_size = 0

                    if current_size > 500:
                        if current_size == last_size:
                            stable_count += 1
                            if stable_count >= 2:  # Size remained stable over 2 intervals (~4s)
                                ses_ready = True
                                break
                        else:
                            stable_count = 0
                            last_size = current_size

                # Check if process exited naturally
                ret = proc.poll()
                if ret is not None:
                    if output_ses_path.exists() and output_ses_path.stat().st_size > 500:
                        ses_ready = True
                    break

            # Terminate FreeRouting process if still running
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

            if ses_ready and output_ses_path.exists():
                self.sanitize_ses(output_ses_path)
                return FreeRoutingResult(
                    success=True,
                    dsn_path=dsn_path,
                    ses_path=output_ses_path,
                    message=f"FreeRouting routed and saved session successfully in {time.time() - start_time:.1f}s",
                    exit_code=0
                )
            else:
                return FreeRoutingResult(
                    success=False,
                    dsn_path=dsn_path,
                    ses_path=output_ses_path if output_ses_path.exists() else None,
                    message=f"FreeRouting timed out or did not generate SES after {time.time() - start_time:.1f}s",
                    exit_code=proc.poll() or 1
                )

        except Exception as e:
            return FreeRoutingResult(
                success=False,
                dsn_path=dsn_path,
                message=f"FreeRouting execution error: {str(e)}",
                exit_code=1
            )

    def import_ses(self, pcb_path: Path, ses_path: Path, output_pcb_path: Optional[Path] = None) -> Path:
        """
        Imports routed Specctra SES session file back into KiCad PCB using pcbnew API.
        Automatically sanitizes the SES file first to prevent parser crashes.
        """
        pcb_path = Path(pcb_path).resolve()
        ses_path = Path(ses_path).resolve()
        if not pcb_path.exists():
            raise FileNotFoundError(f"Base PCB file not found: {pcb_path}")
        if not ses_path.exists():
            raise FileNotFoundError(f"SES file not found: {ses_path}")

        # Always sanitize SES prior to import
        self.sanitize_ses(ses_path)

        if output_pcb_path is None:
            output_pcb_path = pcb_path.with_name(pcb_path.stem + "_routed.kicad_pcb")
        else:
            output_pcb_path = Path(output_pcb_path).resolve()

        # 1. Try KiCad Python pcbnew native import
        k_py = self._get_kicad_python()
        if k_py:
            cmd = [str(k_py), "-c", f"import pcbnew; b = pcbnew.LoadBoard(r'{pcb_path}'); pcbnew.ImportSpecctraSES(b, r'{ses_path}'); b.Save(r'{output_pcb_path}')"]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if output_pcb_path.exists():
                return output_pcb_path

        # 2. Fallback to direct import if running under KiCad Python
        try:
            import pcbnew
            b = pcbnew.LoadBoard(str(pcb_path))
            pcbnew.ImportSpecctraSES(b, str(ses_path))
            b.Save(str(output_pcb_path))
            if output_pcb_path.exists():
                return output_pcb_path
        except Exception:
            pass

        raise RuntimeError(f"Specctra SES import failed for {ses_path}")


