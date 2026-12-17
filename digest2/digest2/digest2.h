// digest2.h
//
// Public domain.

#include <stdint.h>
#ifndef D2_NO_REGEX
#include <regex.h>
#endif
#include <sys/stat.h>
#ifndef D2_NO_LIBXML
#include <libxml/tree.h>
#include <libxml/parser.h>
#include <libxml/xpath.h>
#endif
#include "common.h"
#include "d2model.h"

// M_PI is in math.h, but not defined in some strict modes
#ifndef M_PI
#define M_PI 3.14159265358979323846264338327
#endif

// typedefs
//-----------------------------------------------------------------------------

// observation.
typedef struct {
  double mjd;                   // modified julian date
  double ra;                    // radians
  double dec;
  double vmag;                  // observed magnitude, normalized to V band.
  // 0 means no magnitude.
  int site;                     // index into site table.  basically an integer form of the
  // MPC three character obscode.
  _Bool spacebased;
  double earth_observer[3];
  double rmsRA;
  double rmsDec;
} observation;

// site.  observatory site parallax constants and standard observational error
typedef struct {
  double longitude;             // unit is circles
  double rhoCosPhi;             // unit is AU
  double rhoSinPhi;
  double obsErr;                // unit is radians
} site;

// tkstatus.  traklet status, during processing and as a result code.
typedef enum {
  INVALID,
  UNPROC,
  ACRON,
  FAIL,
  SUCCESS
} tkstatus;

typedef struct {
  double rawScore;
  double noIdScore;
  _Bool tagInClass[QX][EX][IX][HX];
  _Bool tagOutOfClass[QX][EX][IX][HX];
  double sumAllInClass;
  double sumUnkInClass;
  double sumAllOutOfClass;
  double sumUnkOutOfClass;
  _Bool dInClass[QX][EX][IX][HX];
  _Bool dOutOfClass[QX][EX][IX][HX];
} perClass;

// Forward declaration for orbit collection buffer (defined in d2lib.h).
// NULL when not collecting orbits (default via calloc).
#ifndef D2LIB_H
typedef struct d2_orbit_buffer d2_orbit_buffer;
#endif

// tracklet.  struct holds working variables and everything associated with
// computing scores for a single tracklet.
//
// Longest tracklet key kept, in characters.  Must match DESIG_MAX in
// src/digest2/observation.py.
#define D2_DESIG_MAX 63

// note: some code relies on this structure being zero initialized.
typedef struct {
  // these few elements really describe the tracklet
  tkstatus status;
  // MPC 80-column: the first 12 columns of the line.  ADES: the tracklet key
  // (trkSub, else provID, else permID), which can be longer than 12
  // characters; keys longer than D2_DESIG_MAX are truncated to D2_DESIG_MAX
  // characters (the Python package does the same, see observation.py).
  char desig[D2_DESIG_MAX + 1];
  observation *olist;
  int obsCap;                   // allocated capacity of olist
  // for status=INVALID, this is the number of consecutive
  // invalid lines.  otherwise, it is the number of valid
  // observations in olist.
  int lines;

  // distance independent working variables.  computed over the course
  // of processing the tracklet.
  observation obsPair[2];       // two obs defining motion vector
  double obsErr[2];             // observational error for two obs
  _Bool noObsErr;               // true if both of above == 0
  uint64_t rand64;              // LCG random numuber
  double vmag;                  // composite value for the tracklet
  double sun_observer[2][3];    // vectors at times t0 and t1
  double observer_object_unit[2][3]; // vectors at times t0 and t1
  double dt;                    // t1 - t0
  double invdt;                 // 1/dt
  double invdtsq;               // 1/(dt**2)
  double soe, coe;
  double rms;

  // distance dependent working variables.  these are computed separately
  // for each distance considered.
  double sun_object0[3];
  double sun_object0_mag;
  double sun_object0_magsq;

  double observer_object0[3];
  double observer_object0_mag;

  double observer1_object0[3];
  double observer1_object0_mag;
  double observer1_object0_magsq;

  double tz;
  double hmag;
  int hmag_bin;
  _Bool dAnyTag;
  _Bool dTag[QX][EX][IX][HX];
  int dTagList[512];            // flat indices of tagged bins for sparse clearing
  int dTagCount;                // number of entries in dTagList

  double rmsPrime;
  _Bool isAdes;
  d2_orbit_buffer *orbit_buf;   // NULL when not collecting (default via calloc)
  perClass *class;              // array, extent = nClassesComputed
  int *classFilter;             // per-tracklet class indices (NULL = use globals)
  int nClassFilter;             // number of entries in classFilter
  char *outputBuf;              // per-tracklet formatted output buffer
  int outputBufSize;            // allocated size of outputBuf
} tracklet;

typedef struct {
  // various intermediate values, useful for generating statistics after
  // the fit is done
  int nObs;
  double mRot[3][3];            // rotation matrix
  double ra0;                   // ra offset
  double (*rs)[2];              // rotated ra and dec
  double t0;                    // time offset
  double *ntime;                // normalized times
  // fit solution parameters
  double r0;
  double rr;
  double d0;
  double dr;
} gcfparam;

#define LINE_SIZE 400
#define FIELD_SIZE 40
extern char line[LINE_SIZE];
extern char field[FIELD_SIZE];

extern char *fnConfig;
extern char *fnCSV;
extern char *fnModel;
extern char *fnOCD;

extern char msgAccess[];
extern char msgCSVData[];
extern char msgCSVHeader[];
extern char msgMemory[];
extern char msgOpen[];
extern char msgRead[];
extern char msgReadInvalid[];
extern char msgWrite[];
extern char msgStatus[];
extern char msgThread[];
extern char msgUsage[];
extern char msgVersion[];
extern char msgLimitClassNotConfig[];
extern char msgLimitScoreNotConfig[];

#define obscodeNamespaceSize 3600
extern site siteTable[obscodeNamespaceSize];
extern double K, INV_K, U, TWO_PI;
extern uint64_t LCGA, LCGM;
extern double invLCGM;
extern double arcsecrad;
extern int nClassCompute;
extern int classCompute[D2CLASSES];
extern double obsErr;
#ifndef D2_NO_REGEX
extern regex_t rxObsErr;
extern regex_t rxLimit;
#endif
extern int cores;
extern int limit;
void fatal(char *msg);
void fatal1(char *msg, char *arg);

extern _Bool cpuSpec;
extern _Bool modelSpec;
extern _Bool ocdSpec;
extern _Bool classPossible;
extern _Bool raw, noid;
extern _Bool headings, rms, repeatable, rmsPrime, noThreshold;
extern _Bool limitSpec;
extern _Bool limitRaw;
extern int nClassCompute;
extern int nClassColumns;
extern int classCompute[D2CLASSES];
extern int classColumn[D2CLASSES];
extern int limitClass;

// functions in d2cli.c
char *CPspec(char *fn, _Bool spec);
FILE *openCP(char *fn, _Bool spec, char *mode);
char *parseCl(int argc, char **argv);
void readConfig();

// functions in d2modelio.c
void mustReadCSV(struct stat *);
void mustReadModel();
void mustReadModelStatCSV();
void writeModel(struct stat *);

// functions in mpc.c
_Bool getOCD();
void mustReadOCD();
void mustReadGetOCD();
int parseCod3(char *);
_Bool parseMpc80(char *line, observation * obsp);
_Bool parseMpcSat(char *line, observation * obsp);
_Bool parseMpcRoving(char *line, observation * obsp);

// functions in d2math.c
void initGlobals(void);
void score(tracklet * tk);
double tkRand(tracklet * tk);
double *roving_position(double x, double y, double altitiude);

// functions in d2ades.c
#ifndef D2_NO_LIBXML
tracklet * parse_ades(const char * filepath);
void parseOpticalNodes(xmlNodeSetPtr nodes, tracklet * tk, observation * obs1);
#endif

void eval(tracklet * tk);
tracklet *resetInvalid(void);
tracklet *resetValid(char * desig, observation * obsp);
void continueValid(tracklet * tk, char * desig, observation * obsp);
void continueInvalid(tracklet * tk);
void ringAdd(tracklet * tk);
