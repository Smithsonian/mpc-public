"""Shared fixtures for digest2 tests."""

import os
from pathlib import Path

import pytest


@pytest.fixture
def digest2_dir():
    """Return the path to the digest2 package root."""
    return Path(__file__).parent.parent


@pytest.fixture
def model_path(digest2_dir):
    """Return path to the population model CSV."""
    return str(digest2_dir / "population" / "digest2.model.csv")


@pytest.fixture
def obscodes_path(digest2_dir):
    """Return path to the observatory codes file."""
    p = digest2_dir / "digest2" / "digest2.obscodes"
    if not p.exists():
        pytest.skip("digest2.obscodes not found (run: curl -o digest2/digest2.obscodes "
                     "https://minorplanetcenter.net/iau/lists/ObsCodes.html)")
    return str(p)


@pytest.fixture
def sample_obs_path(digest2_dir):
    """Return path to sample.obs."""
    return str(digest2_dir / "digest2" / "sample.obs")


@pytest.fixture
def sample_xml_path(digest2_dir):
    """Return path to sample.xml."""
    p = digest2_dir / "digest2" / "sample.xml"
    if not p.exists():
        pytest.skip("sample.xml not found")
    return str(p)


@pytest.fixture
def sample_psv_path(digest2_dir):
    """Return path to sample.psv."""
    return str(digest2_dir / "digest2" / "sample.psv")


@pytest.fixture
def mpc_config_path(digest2_dir):
    """Return path to the MPC.config in population/."""
    return str(digest2_dir / "population" / "MPC.config")


@pytest.fixture
def empty_config_path(tmp_path):
    """Return path to an empty config file."""
    p = tmp_path / "empty.config"
    p.write_text("# empty config\n")
    return str(p)


# Three Z23 observations of 2020 CD3 from issue #134, as submitted: the last
# column, remarks, is empty, so every row ends with "|".
ISSUE_134_PSV = """\
provID|trkSub|mode|stn|prog|obsTime|ra|dec|rmsRA|rmsDec|astCat|mag|rmsMag|band|photCat|photAp|logSNR|seeing|exp|notes|obsID|trkID|trkMPC|rmsFit|nStars|ref|disc|subFmt|precTime|precRA|precDec|remarks
2020 CD3   |K20C03D| CCD|Z23 |  01|2020-03-06T05:45:49.133Z|216.673558|31.586067|       |       | Gaia2|23.3  |      |   G|       |      |      |      |     |K    |LTjC6l010000ETHc060000009|00000GDVPa|K20C03D|      |      |MPS  1528494|    |   M92|       1|0.001 |0.01   |
2020 CD3   |K20C03D| CCD|Z23 |  01|2020-03-06T05:54:41.270Z|216.664646|31.586058|       |       | Gaia2|23.7  |      |   G|       |      |      |      |     |K    |LTjC6l010000ETHc06000000A|00000GDVPa|K20C03D|      |      |MPS  1528494|    |   M92|       1|0.001 |0.01   |
2020 CD3   |K20C03D| CCD|Z23 |  01|2020-03-06T06:02:59.539Z|216.65635|31.585933|       |       | Gaia2|23.6  |      |   G|       |      |      |      |     |K    |LTjC6l010000ETHc06000000B|00000GDVPa|K20C03D|      |      |MPS  1528494|    |   M92|       1|0.001 |0.01   |
"""
