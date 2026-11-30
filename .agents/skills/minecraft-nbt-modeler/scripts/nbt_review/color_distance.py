"""Convert the viewer's 8-bit sRGB samples to Oklab for color comparison."""

import numpy as np

from nbt_review.detail_level import block_activity_samples


_encoded = np.arange(256,dtype=float)/255
_LINEAR_SRGB = np.where(_encoded<=.04045,_encoded/12.92,((_encoded+.055)/1.055)**2.4)
# Björn Ottosson's updated D65 linear sRGB matrices.
# https://bottosson.github.io/posts/oklab/#converting-from-linear-srgb-to-oklab
_RGB_TO_LMS = np.array([
    [.4122214708,.5363325363,.0514459929],
    [.2119034982,.6806995451,.1073969566],
    [.0883024619,.2817188376,.6299787005],
])
_LMS_TO_OKLAB = np.array([
    [.2104542553,.7936177850,-.0040720468],
    [1.9779984951,-2.4285922050,.4505937099],
    [.0259040371,.7827717662,-.8086757660],
])


def oklab(rgb):
    """Convert integer sRGB triples in [0, 255] to display-referred Oklab."""
    return np.cbrt(_LINEAR_SRGB[rgb]@_RGB_TO_LMS.T)@_LMS_TO_OKLAB.T


def block_color_errors(rgb,owners,sample):
    """Measure mean pixel deltaE OK on an already qualified common mask."""
    positions,groups,counts,_ = block_activity_samples(owners,sample)
    reference,*variants = (oklab(image[sample]) for image in rgb)
    profiles = []
    for image in variants:
        errors = np.linalg.norm(reference-image,axis=-1)
        means = np.bincount(groups,weights=errors,minlength=len(counts))/counts
        profiles.append((float(errors.mean()),means))
    return positions,counts,profiles
