"""Country reference flag and hero banner badge helpers for NexusVault."""

from __future__ import annotations

import html
from typing import Any


COUNTRY_FLAG_EMOJI: dict[str, str] = {
    "NG": "\U0001F1F3\U0001F1EC",
    "GH": "\U0001F1EC\U0001F1ED",
    "KE": "\U0001F1F0\U0001F1EA",
    "ZA": "\U0001F1FF\U0001F1E6",
    "EG": "\U0001F1EA\U0001F1EC",
    "ET": "\U0001F1EA\U0001F1F9",
    "RW": "\U0001F1F7\U0001F1FC",
    "TZ": "\U0001F1F9\U0001F1FF",
    "UG": "\U0001F1FA\U0001F1EC",
    "US": "\U0001F1FA\U0001F1F8",
    "GB": "\U0001F1EC\U0001F1E7",
    "DE": "\U0001F1E9\U0001F1EA",
    "FR": "\U0001F1EB\U0001F1F7",
}


_COUNTRY_SVG_BADGES: dict[str, str] = {
    "NG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="1" height="2" x="0" fill="#008751"/>'
        '<rect width="1" height="2" x="1" fill="#FFFFFF"/>'
        '<rect width="1" height="2" x="2" fill="#008751"/>'
        "</svg>"
    ),
    "GH": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="2" y="0" fill="#006B3F"/>'
        '<rect width="3" height="1.333" y="0" fill="#FCD116"/>'
        '<rect width="3" height="0.667" y="0" fill="#CE1126"/>'
        '<polygon points="1.5,0.68 1.62,1.05 2.0,1.05 1.69,1.27 1.81,1.64 1.5,1.41 1.19,1.64 1.31,1.27 1.0,1.05 1.38,1.05" fill="#000000"/>'
        "</svg>"
    ),
    "KE": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="0.6" y="0" fill="#000000"/>'
        '<rect width="3" height="0.13" y="0.6" fill="#FFFFFF"/>'
        '<rect width="3" height="0.54" y="0.73" fill="#BB0000"/>'
        '<rect width="3" height="0.13" y="1.27" fill="#FFFFFF"/>'
        '<rect width="3" height="0.6" y="1.4" fill="#006600"/>'
        '<ellipse cx="1.5" cy="1.0" rx="0.24" ry="0.52" fill="#BB0000" stroke="#FFFFFF" stroke-width="0.06"/>'
        "</svg>"
    ),
    "ZA": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="1" y="0" fill="#E03C31"/>'
        '<rect width="3" height="1" y="1" fill="#001489"/>'
        '<polygon points="0,0 1.25,1 0,2" fill="#007749"/>'
        '<polygon points="0,0.22 0.92,1 0,1.78" fill="#FFB81C"/>'
        '<polygon points="0,0.42 0.68,1 0,1.58" fill="#000000"/>'
        "</svg>"
    ),
    "FR": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="1" height="2" x="0" fill="#002395"/>'
        '<rect width="1" height="2" x="1" fill="#FFFFFF"/>'
        '<rect width="1" height="2" x="2" fill="#ED2939"/>'
        "</svg>"
    ),
    "DE": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="0.67" y="0" fill="#000000"/>'
        '<rect width="3" height="0.67" y="0.67" fill="#DD0000"/>'
        '<rect width="3" height="0.66" y="1.33" fill="#FFCE00"/>'
        "</svg>"
    ),
    "ET": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="0.67" y="0" fill="#078930"/>'
        '<rect width="3" height="0.67" y="0.67" fill="#FCDD09"/>'
        '<rect width="3" height="0.66" y="1.33" fill="#DA121A"/>'
        '<circle cx="1.5" cy="1.0" r="0.46" fill="#0F47AF"/>'
        '<polygon points="1.5,0.64 1.59,0.92 1.88,0.92 1.65,1.08 1.74,1.36 1.5,1.19 1.26,1.36 1.35,1.08 1.12,0.92 1.41,0.92" fill="none" stroke="#FCDD09" stroke-width="0.06"/>'
        "</svg>"
    ),
    "RW": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="1.0" y="0" fill="#00A1DE"/>'
        '<rect width="3" height="0.5" y="1.0" fill="#FAD201"/>'
        '<rect width="3" height="0.5" y="1.5" fill="#20603D"/>'
        '<circle cx="2.35" cy="0.48" r="0.22" fill="#E5BE01"/>'
        "</svg>"
    ),
    "TZ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<polygon points="0,0 3,0 0,2" fill="#1EB53A"/>'
        '<polygon points="3,0 3,2 0,2" fill="#00A3DD"/>'
        '<polygon points="0,1.62 2.43,0 3,0 3,0.38 0.57,2 0,2" fill="#FCD116"/>'
        '<polygon points="0,1.76 2.64,0 3,0 3,0.24 0.36,2 0,2" fill="#000000"/>'
        "</svg>"
    ),
    "UG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="0.334" y="0" fill="#000000"/>'
        '<rect width="3" height="0.334" y="0.333" fill="#FCDC04"/>'
        '<rect width="3" height="0.334" y="0.666" fill="#D90000"/>'
        '<rect width="3" height="0.334" y="1.0" fill="#000000"/>'
        '<rect width="3" height="0.334" y="1.333" fill="#FCDC04"/>'
        '<rect width="3" height="0.334" y="1.666" fill="#D90000"/>'
        '<circle cx="1.5" cy="1.0" r="0.34" fill="#FFFFFF"/>'
        '<circle cx="1.5" cy="1.0" r="0.14" fill="#D90000"/>'
        "</svg>"
    ),
    "US": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="2" fill="#B22234"/>'
        '<rect width="3" height="0.154" y="0.154" fill="#FFFFFF"/>'
        '<rect width="3" height="0.154" y="0.462" fill="#FFFFFF"/>'
        '<rect width="3" height="0.154" y="0.769" fill="#FFFFFF"/>'
        '<rect width="3" height="0.154" y="1.077" fill="#FFFFFF"/>'
        '<rect width="3" height="0.154" y="1.385" fill="#FFFFFF"/>'
        '<rect width="3" height="0.154" y="1.692" fill="#FFFFFF"/>'
        '<rect width="1.25" height="1.077" x="0" y="0" fill="#3C3B6E"/>'
        "</svg>"
    ),
    "GB": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;">'
        '<rect width="3" height="2" fill="#012169"/>'
        '<polygon points="0,0 0.34,0 3,1.77 3,2 2.66,2 0,0.23" fill="#FFFFFF"/>'
        '<polygon points="3,0 2.66,0 0,1.77 0,2 0.34,2 3,0.23" fill="#FFFFFF"/>'
        '<polygon points="0,0 0.2,0 3,1.87 3,2 2.8,2 0,0.13" fill="#C8102E"/>'
        '<polygon points="3,0 2.8,0 0,1.87 0,2 0.2,2 3,0.13" fill="#C8102E"/>'
        '<rect width="3" height="0.66" y="0.67" fill="#FFFFFF"/>'
        '<rect width="0.66" height="2" x="1.17" fill="#FFFFFF"/>'
        '<rect width="3" height="0.4" y="0.8" fill="#C8102E"/>'
        '<rect width="0.4" height="2" x="1.3" fill="#C8102E"/>'
        "</svg>"
    ),
    "AE": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#00732F"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#FF0000"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FF0000" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "AO": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#CC092F"/><rect width="3" height="0.67" y="0.67" fill="#000000"/><rect width="3" height="0.66" y="1.33" fill="#FFCB00"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFCB00" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "BF": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#EF2B2D"/><rect width="3" height="0.67" y="0.67" fill="#009E49"/><rect width="3" height="0.66" y="1.33" fill="#FCD116"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FCD116" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "BI": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#1EB53A"/><rect width="3" height="0.67" y="0.67" fill="#CE1126"/><rect width="3" height="0.66" y="1.33" fill="#FFFFFF"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "BJ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#008751"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#E8112D"/><circle cx="1.5" cy="1.0" r="0.28" fill="#E8112D" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "BW": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#6DA9D2"/><rect width="3" height="0.67" y="0.67" fill="#000000"/><rect width="3" height="0.66" y="1.33" fill="#FFFFFF"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CD": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#007FFF"/><rect width="3" height="0.67" y="0.67" fill="#F7D618"/><rect width="3" height="0.66" y="1.33" fill="#CE1021"/><circle cx="1.5" cy="1.0" r="0.28" fill="#CE1021" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CF": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#003082"/><rect width="3" height="0.67" y="0.67" fill="#00853F"/><rect width="3" height="0.66" y="1.33" fill="#FFCE00"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFCE00" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#009543"/><rect width="3" height="0.67" y="0.67" fill="#FBDE4A"/><rect width="3" height="0.66" y="1.33" fill="#DC241F"/><circle cx="1.5" cy="1.0" r="0.28" fill="#DC241F" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CI": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#F77F00"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#009E60"/><circle cx="1.5" cy="1.0" r="0.28" fill="#009E60" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CM": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#007A5E"/><rect width="3" height="0.67" y="0.67" fill="#CE1126"/><rect width="3" height="0.66" y="1.33" fill="#FCD116"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FCD116" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "CV": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#003893"/><rect width="3" height="0.67" y="0.67" fill="#CF2027"/><rect width="3" height="0.66" y="1.33" fill="#F7D116"/><circle cx="1.5" cy="1.0" r="0.28" fill="#F7D116" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "DJ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#6AB2E7"/><rect width="3" height="0.67" y="0.67" fill="#12AD2B"/><rect width="3" height="0.66" y="1.33" fill="#D7141A"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D7141A" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "DZ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#006233"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#D21034"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D21034" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "EG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#CE1126"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#C09300"/><circle cx="1.5" cy="1.0" r="0.28" fill="#C09300" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "EH": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#000000"/><rect width="3" height="0.67" y="0.67" fill="#007A3D"/><rect width="3" height="0.66" y="1.33" fill="#C8102E"/><circle cx="1.5" cy="1.0" r="0.28" fill="#C8102E" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "ER": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#4189DD"/><rect width="3" height="0.67" y="0.67" fill="#12AD2B"/><rect width="3" height="0.66" y="1.33" fill="#EA0437"/><circle cx="1.5" cy="1.0" r="0.28" fill="#EA0437" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "GA": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#009E60"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#3A75C4"/><circle cx="1.5" cy="1.0" r="0.28" fill="#3A75C4" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "GM": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#CE1126"/><rect width="3" height="0.67" y="0.67" fill="#0C1C8C"/><rect width="3" height="0.66" y="1.33" fill="#3A7728"/><circle cx="1.5" cy="1.0" r="0.28" fill="#3A7728" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "GN": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#CE1126"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#009460"/><circle cx="1.5" cy="1.0" r="0.28" fill="#009460" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "GQ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#3E9A04"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#E32118"/><circle cx="1.5" cy="1.0" r="0.28" fill="#E32118" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "GW": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#CE1126"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#009E49"/><circle cx="1.5" cy="1.0" r="0.28" fill="#009E49" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "KM": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#3A75C4"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#CE1126"/><circle cx="1.5" cy="1.0" r="0.28" fill="#CE1126" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "LR": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#BF0A30"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#002868"/><circle cx="1.5" cy="1.0" r="0.28" fill="#002868" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "LS": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#00209F"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#009543"/><circle cx="1.5" cy="1.0" r="0.28" fill="#009543" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "LY": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#E70013"/><rect width="3" height="0.67" y="0.67" fill="#000000"/><rect width="3" height="0.66" y="1.33" fill="#239E46"/><circle cx="1.5" cy="1.0" r="0.28" fill="#239E46" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MA": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#C1272D"/><rect width="3" height="0.67" y="0.67" fill="#006233"/><rect width="3" height="0.66" y="1.33" fill="#FCD116"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FCD116" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#FC3D32"/><rect width="3" height="0.67" y="0.67" fill="#007E3A"/><rect width="3" height="0.66" y="1.33" fill="#FFFFFF"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "ML": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#14B53A"/><rect width="3" height="0.67" y="0.67" fill="#FCD116"/><rect width="3" height="0.66" y="1.33" fill="#CE1126"/><circle cx="1.5" cy="1.0" r="0.28" fill="#CE1126" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MR": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#00A95C"/><rect width="3" height="0.67" y="0.67" fill="#FFD100"/><rect width="3" height="0.66" y="1.33" fill="#D01C1F"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D01C1F" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MU": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#EA2839"/><rect width="3" height="0.67" y="0.67" fill="#1A206D"/><rect width="3" height="0.66" y="1.33" fill="#FFD500"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FFD500" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MW": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#000000"/><rect width="3" height="0.67" y="0.67" fill="#CE1126"/><rect width="3" height="0.66" y="1.33" fill="#339E35"/><circle cx="1.5" cy="1.0" r="0.28" fill="#339E35" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "MZ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#007168"/><rect width="3" height="0.67" y="0.67" fill="#FCE100"/><rect width="3" height="0.66" y="1.33" fill="#D21034"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D21034" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "NA": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#003580"/><rect width="3" height="0.67" y="0.67" fill="#009543"/><rect width="3" height="0.66" y="1.33" fill="#D21034"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D21034" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "NE": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#E05206"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#0DB02B"/><circle cx="1.5" cy="1.0" r="0.28" fill="#0DB02B" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SC": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#0F172A"/><rect width="3" height="0.67" y="0.67" fill="#38BDF8"/><rect width="3" height="0.66" y="1.33" fill="#F8FAFC"/><circle cx="1.5" cy="1.0" r="0.28" fill="#F8FAFC" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SD": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#0F172A"/><rect width="3" height="0.67" y="0.67" fill="#38BDF8"/><rect width="3" height="0.66" y="1.33" fill="#F8FAFC"/><circle cx="1.5" cy="1.0" r="0.28" fill="#F8FAFC" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SL": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#0F172A"/><rect width="3" height="0.67" y="0.67" fill="#38BDF8"/><rect width="3" height="0.66" y="1.33" fill="#F8FAFC"/><circle cx="1.5" cy="1.0" r="0.28" fill="#F8FAFC" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SN": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#00853F"/><rect width="3" height="0.67" y="0.67" fill="#FDEF42"/><rect width="3" height="0.66" y="1.33" fill="#E31B23"/><circle cx="1.5" cy="1.0" r="0.28" fill="#E31B23" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SO": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#4189DD"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#FCD116"/><circle cx="1.5" cy="1.0" r="0.28" fill="#FCD116" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SS": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#0F47AF"/><rect width="3" height="0.67" y="0.67" fill="#DA121A"/><rect width="3" height="0.66" y="1.33" fill="#078930"/><circle cx="1.5" cy="1.0" r="0.28" fill="#078930" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "ST": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#12AD2B"/><rect width="3" height="0.67" y="0.67" fill="#FFCE00"/><rect width="3" height="0.66" y="1.33" fill="#D21034"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D21034" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "SZ": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#3E5EB9"/><rect width="3" height="0.67" y="0.67" fill="#FFD900"/><rect width="3" height="0.66" y="1.33" fill="#B11623"/><circle cx="1.5" cy="1.0" r="0.28" fill="#B11623" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "TD": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#002664"/><rect width="3" height="0.67" y="0.67" fill="#FECB00"/><rect width="3" height="0.66" y="1.33" fill="#C60C30"/><circle cx="1.5" cy="1.0" r="0.28" fill="#C60C30" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "TG": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#006A4E"/><rect width="3" height="0.67" y="0.67" fill="#FFCE00"/><rect width="3" height="0.66" y="1.33" fill="#D21034"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D21034" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "TN": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#E70013"/><rect width="3" height="0.67" y="0.67" fill="#FFFFFF"/><rect width="3" height="0.66" y="1.33" fill="#E70013"/><circle cx="1.5" cy="1.0" r="0.28" fill="#E70013" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "ZM": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#198A00"/><rect width="3" height="0.67" y="0.67" fill="#EF7D00"/><rect width="3" height="0.66" y="1.33" fill="#DE2010"/><circle cx="1.5" cy="1.0" r="0.28" fill="#DE2010" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),
    "ZW": (
        '<svg width="30" height="20" viewBox="0 0 3 2" style="border-radius:3px;flex-shrink:0;display:block;"><rect width="3" height="0.67" y="0" fill="#006400"/><rect width="3" height="0.67" y="0.67" fill="#FFD200"/><rect width="3" height="0.66" y="1.33" fill="#D40000"/><circle cx="1.5" cy="1.0" r="0.28" fill="#D40000" stroke="#FFFFFF" stroke-width="0.05"/></svg>'
    ),

}


def normalize_code(code: Any, fallback: str = "NG") -> str:
    cleaned = str(code or "").strip().upper()
    if len(cleaned) == 2 and cleaned.isalpha() and cleaned.isascii():
        return cleaned
    fb = str(fallback or "NG").strip().upper()
    return fb if (len(fb) == 2 and fb.isalpha() and fb.isascii()) else "NG"


def _regional_indicator_flag(cc: str) -> str:
    base = 0x1F1E6
    return chr(base + (ord(cc[0]) - 65)) + chr(base + (ord(cc[1]) - 65))


def get_country_flag_emoji(code: Any, fallback_emoji: str = "\U0001F3F3\uFE0F") -> str:
    cc = normalize_code(code, fallback="NG")
    if cc in COUNTRY_FLAG_EMOJI:
        return COUNTRY_FLAG_EMOJI[cc]
    if len(cc) == 2 and cc.isalpha() and cc.isascii():
        return _regional_indicator_flag(cc)
    return fallback_emoji


def get_country_flag_markup(code: Any) -> str:
    """Return an inline SVG flag when available, otherwise an escaped regional-indicator span."""
    cc = normalize_code(code, fallback="NG")
    if cc in _COUNTRY_SVG_BADGES:
        return _COUNTRY_SVG_BADGES[cc]
    safe_emoji = html.escape(get_country_flag_emoji(cc))
    return f'<span style="font-family:\'Segoe UI Emoji\',\'Apple Color Emoji\',sans-serif;line-height:1;">{safe_emoji}</span>'


def get_abbreviated_country_label(code: Any) -> str:
    """Return a compact abbreviated country code (never full country name)."""
    return normalize_code(code, fallback="NG")


def render_hero_jurisdiction_strip(active_code: Any, base_code: str = "NG", include_base: bool = False) -> str:
    """Render reference country flag at bottom-left for active jurisdiction."""
    base_cc = normalize_code(base_code, fallback="NG")
    active_cc = normalize_code(active_code, fallback=base_cc)
    if active_cc == base_cc and not include_base:
        return ""
    active_flag = get_country_flag_markup(active_cc)
    return (
        '<div class="nv-hero-flags nv-hero-flag-under-subtitle" '
        'style="position:static;margin-top:6px;z-index:2;display:inline-flex;align-items:center;">'
        f'<span class="nv-flag-chip nv-flag-active" style="display:inline-flex;align-items:center;gap:5px;'
        f'padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:700;'
        f'background:rgba(56,189,248,0.18);border:1px solid rgba(125,211,252,0.55);color:#e0f2fe;">'
        f'{active_flag}</span>'
        "</div>"
    )
