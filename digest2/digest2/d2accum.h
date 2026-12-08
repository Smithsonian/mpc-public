// Opt-in diagnostics and quadrature on the UNCHANGED adaptive C search.
#ifndef D2ACCUM_H
#define D2ACCUM_H
#include <stdint.h>
#include <stdio.h>

// Four entries per method: All NEO, All other, Unk NEO, Unk other.
// First method integrates the stored legacy kernel under d(rho0)d(rho1).
// Second recovers element-space density and includes the finite-chord Jacobian.
// Neither the search nor the legacy bin-tagged scores use these accumulators.
typedef struct d2_accumulation {
    int weighted;
    FILE *trace;
    uint64_t fingerprint;
    unsigned long angle_nodes, accepted_nodes, angle_leaves, distance_nodes;
    unsigned long distance_leaves, negative_second_ranges, singular_nodes;
    unsigned long numerical_failures;
    double distance_width, angle_partition_error;
    double node[8], column[8], total[8];
    double voronoi_node[8], voronoi_column[8], voronoi_total[8];
    double voronoi_angle_previous[8],voronoi_distance_previous[8];
    double voronoi_angle_previous_x,voronoi_distance_previous_x;
    double voronoi_angle_low,voronoi_angle_high,voronoi_angle_width;
    double voronoi_distance_width,voronoi_range_partition_error;
    int voronoi_angle_has_previous,voronoi_distance_has_previous;
    double d_low, d_high;
    int ra_offset, dec_offset, accepted;
    double q, e, inc, h, rho2, range_jacobian, element_factor;
    double angle_width, expected_angle_width;
} d2_accumulation;

// Relative |d(elements)/d(endpoint solid angles,rho0,alpha)|.
// The omitted constant 2/(K^3 dt^3) cancels within each tracklet's ratio.
double d2_endpoint_measure(double rho0, double rho1, double b, double tz,
                           double angle, double a, double e, double inc_rad);
double d2_density_scale(int iq, int ie, int ii, int ih);
#endif
