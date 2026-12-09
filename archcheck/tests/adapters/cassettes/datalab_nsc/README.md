# datalab_nsc cassettes

`sia_nsc_dr2_227.525_-27.026.xml` is a **real** response from
`https://datalab.noirlab.edu/sia/nsc_dr2`, recorded by the Asteroid Institute
for their `cutouts` package
(`cutouts/io/tests/testdata/nsc_dr2/nsc_dr2_227.5251615214173_-27.026013823449265_56775.33880132809.xml`,
https://github.com/B612-Asteroid-Institute/cutouts). It was produced with:

    SIAService("https://datalab.noirlab.edu/sia/nsc_dr2").search(
        (227.5251615214173, -27.026013823449265), size=(20/3600, 20/3600),
        format="all", center="overlaps")

It holds 156 rows (52 CCD images plus their masks and weight maps) at that
position. The archcheck sandbox could not reach Data Lab, so this file was
reused rather than recorded afresh. Re-record from the live service when you can.

The file is redistributed under the cutouts package's licence:

    BSD 3-Clause License
    Copyright (c) 2022, Asteroid Institute
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:
    1. Redistributions of source code must retain the above copyright notice, this
       list of conditions and the following disclaimer.
    2. Redistributions in binary form must reproduce the above copyright notice,
       this list of conditions and the following disclaimer in the documentation
       and/or other materials provided with the distribution.
    3. Neither the name of the copyright holder nor the names of its
       contributors may be used to endorse or promote products derived from
       this software without specific prior written permission.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
    AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
    IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
    DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
    FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
    DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
    SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
    CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
    OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
    OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
