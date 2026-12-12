"""
test_freerouting_bridge.py
==========================
Unit tests for bridge/freerouting_bridge.py
"""
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from bridge.freerouting_bridge import FreeRoutingBridge, FreeRoutingResult

def test_freerouting_bridge_init():
    bridge = FreeRoutingBridge(freerouting_jar_path="/tmp/freerouting.jar")
    assert bridge.jar_path == "/tmp/freerouting.jar"

def test_run_freerouting_missing_dsn():
    bridge = FreeRoutingBridge()
    res = bridge.run_freerouting(Path("/nonexistent/board.dsn"))
    assert not res.success
    assert res.exit_code == 1
    assert "DSN file not found" in res.message

@patch("subprocess.run")
def test_export_dsn_mock(mock_run, tmp_path):
    pcb_file = tmp_path / "board.kicad_pcb"
    pcb_file.write_text("(kicad_pcb)")
    dsn_file = tmp_path / "board.dsn"
    dsn_file.write_text("(dsn)")

    mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

    bridge = FreeRoutingBridge()
    result_dsn = bridge.export_dsn(pcb_file, dsn_file)
    assert result_dsn == dsn_file
    mock_run.assert_called_once()

def test_discover_freerouting_local():
    bridge = FreeRoutingBridge()
    discovered = bridge._discover_freerouting()
    if discovered:
        assert discovered.exists()
        assert "freerouting" in discovered.name.lower()

def test_generate_rules_file(tmp_path):
    bridge = FreeRoutingBridge()
    dsn_path = tmp_path / "test_board.dsn"
    dsn_path.write_text("(pcb test_board.dsn)")
    
    net_classes = {
        "power": {
            "width": 0.5,
            "nets": ["PWR_5V", "PWR_GND"]
        },
        "spi": {
            "width": 0.25,
            "nets": ["SPI_SCK", "SPI_MOSI"]
        }
    }
    
    rules_path = bridge.generate_rules_file(
        dsn_path=dsn_path,
        net_classes=net_classes,
        default_trace_width=0.20,
        clearance=0.15
    )
    assert rules_path.exists()
    content = rules_path.read_text(encoding="utf-8")
    assert "(rules PCB test_board.dsn" in content
    assert "(width 200.0)" in content
    assert "(clearance 150.0)" in content
    assert "(class power" in content
    assert '"PWR_5V" "PWR_GND"' in content
    assert "(width 500.0)" in content
    assert "(class spi" in content
    assert '"SPI_SCK" "SPI_MOSI"' in content
    assert "(width 250.0)" in content

@patch("subprocess.run")
def test_run_freerouting_with_rules(mock_run, tmp_path):
    bridge = FreeRoutingBridge()
    dsn_path = tmp_path / "test_board.dsn"
    dsn_path.write_text("(pcb test)")
    rules_path = tmp_path / "test_board.rules"
    rules_path.write_text("(rules test)")
    ses_path = tmp_path / "test_board.ses"
    ses_path.write_text("(session test)")

    mock_run.return_value = MagicMock(returncode=0, stdout="OK", stderr="")
    
    res = bridge.run_freerouting(dsn_path=dsn_path, output_ses_path=ses_path, rules_path=rules_path)
    assert res.success
    mock_run.assert_called_once()
    cmd_args = mock_run.call_args[0][0]
    assert "-dr" in cmd_args
    assert str(rules_path) in cmd_args

