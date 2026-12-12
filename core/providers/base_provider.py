"""
base_provider.py
================
Abstract base class and normalized data structures for multi-provider component fetchers.

Data honesty contract (schema v2):
    Every result carries ``data_source``:
      - "live"        -> fetched from a sanctioned distributor API (e.g. Mouser) at ``fetched_at``
      - "quote"       -> taken from a real fab quotation (e.g. PCBWay BOM quote) dated ``fetched_at``
      - "unverified"  -> part identity resolved locally; price/stock are UNKNOWN (None)
    Consumers must never present "unverified" price/stock as real values.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any

DATA_SOURCES = ("live", "quote", "unverified")


@dataclass
class ProviderComponentResult:
    """Standardized component result from a supplier (JLCPCB, PCBWay, Mouser...)."""
    provider: str                   # "jlcpcb", "pcbway", "mouser"
    part_number: str                # supplier / vendor part number (LCSC "C14267", Mouser "187-CL21...")
    mpn: str                        # Manufacturer Part Number: "CH340G", "AMS1117-3.3"
    manufacturer: str               # e.g. "WCH", "Espressif", "AMS"
    description: str                # Human-readable product summary
    package: str                    # e.g. "SOIC-16", "SOT-223", "0603"
    mounting_type: str = "SMD"      # "SMD" or "THT"
    stock_count: Optional[int] = None    # Inventory count; None = unknown
    unit_price_usd: float = 0.0     # Legacy: unit price ONLY when currency == USD and verified, else 0.0
    price_tiers: List[Dict[str, Any]] = field(default_factory=list)  # [{"qty": 10, "price": 0.15}, ...] in `currency`
    library_type: str = "standard"  # JLCPCB: "basic"/"extended" | PCBWay: "standard"/"special"
    datasheet_url: str = ""
    in_stock: bool = False          # True only if stock_count is known and > 0
    extra_meta: Dict[str, Any] = field(default_factory=dict)
    # --- schema v2 ---
    unit_price: Optional[float] = None   # Unit price in `currency` (lowest-qty tier); None = unknown
    currency: str = "USD"
    data_source: str = "unverified"      # one of DATA_SOURCES
    fetched_at: str = ""                 # ISO date/time of the observation
    lead_time_days: Optional[int] = None

    def __post_init__(self):
        if self.data_source not in DATA_SOURCES:
            self.data_source = "unverified"
        if self.data_source == "unverified":
            # Never carry fabricated numbers for unverified data
            self.stock_count = None
            self.unit_price = None
            self.unit_price_usd = 0.0
            self.in_stock = False
            return
        if self.stock_count is not None and self.stock_count > 0:
            self.in_stock = True
        if self.unit_price is None and self.price_tiers:
            self.unit_price = float(self.price_tiers[0].get("price") or 0.0) or None
        if self.currency == "USD" and self.unit_price is not None and not self.unit_price_usd:
            self.unit_price_usd = float(self.unit_price)

    @property
    def verified(self) -> bool:
        return self.data_source in ("live", "quote")


class BaseComponentProvider(ABC):
    """Interfaz abstracta para proveedores de componentes SMT."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Returns the provider unique string identifier."""

    @abstractmethod
    def search(self, query: str, limit: int = 10) -> List[ProviderComponentResult]:
        """Búsqueda general de componentes por término o MPN."""

    @abstractmethod
    def get_by_part_number(self, part_number: str) -> Optional[ProviderComponentResult]:
        """Obtiene información detallada por número de parte del proveedor."""
