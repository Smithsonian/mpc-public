// Optional element-density integration on the existing adaptive C search.
#ifndef D2ACCUM_H
#define D2ACCUM_H
#include <stdint.h>
#include <stdio.h>

#ifndef D2_ACCUMULATION_TYPE_DEFINED
#define D2_ACCUMULATION_TYPE_DEFINED
typedef struct d2_accumulation d2_accumulation;
#endif

// One integration rule: All NEO, All other, Unk NEO, Unk other.
// Trace output is requested only by developer verification, never by the CLI.
struct d2_accumulation {
    int weighted;
    FILE *trace;
    uint64_t fingerprint;
    unsigned long angle_nodes, accepted_nodes, angle_leaves, distance_nodes;
    unsigned long distance_leaves, negative_second_ranges, singular_nodes;
    unsigned long numerical_failures;
    double voronoi_node[4], voronoi_column[4], voronoi_total[4];
    double voronoi_angle_previous[4], voronoi_distance_previous[4];
    double voronoi_angle_previous_x, voronoi_distance_previous_x;
    double voronoi_angle_low, voronoi_angle_high, voronoi_angle_width;
    double voronoi_distance_width, voronoi_range_partition_error;
    int voronoi_angle_has_previous, voronoi_distance_has_previous;
    int ra_offset, dec_offset, accepted;
    double rho2;
};

// Finite-endpoint measure used by the independent six-dimensional check.
double d2_endpoint_measure(double rho0, double rho1, double b, double tz,
                          double angle, double a, double e, double inc_rad);
double d2_density_scale(int iq, int ie, int ii, int ih);
// Shared score/validity policy for native CLI and private Python diagnostics.
const char *d2_accumulation_value(const d2_accumulation *s, int offset,
                                 double *value);
#endif
