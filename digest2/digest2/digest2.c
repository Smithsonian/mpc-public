// digest2.c
//
// Public domain.

/*
This program uses statistical ranging techniques on short arc astrometry to
compute probabilities that observed objects are of various orbit classes.

See external file README for additional information.
*/

#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "digest2.h"
#include "d2accum.h"

// Explicit opt-in diagnostic sidecar. The native observation parser and stdout
// remain untouched; refusing overwrite avoids clobbering a previous experiment.
static FILE *accumulationOutput=NULL;
static FILE *densityNoidOutput=NULL;
static pthread_mutex_t accumulationMutex=PTHREAD_MUTEX_INITIALIZER;
static int accumulationWriteError=0;

static FILE *accumulationOpen(const char *path) {
    int fd=open(path,O_WRONLY|O_CREAT|O_EXCL,0600);
    if(fd<0) {perror(path);exit(1);}
    FILE *output=fdopen(fd,"w");
    if(!output) {close(fd);perror(path);exit(1);}
    return output;
}

static void accumulationSetup(void) {
    // The explicit CLI filename takes precedence over the compatibility env var.
    const char *path=fnDensityOutput ? fnDensityOutput : getenv("DIGEST2_ACCUMULATION_OUTPUT");
    int full=path && *path;
    if (!full && !fnDensityNoidOutput) return;
    if(nClassCompute!=1 || classCompute[0]!=1)
        fatal("Accumulation experiment requires a NEO-only configuration.");
    if(full && fnDensityNoidOutput && !strcmp(path,fnDensityNoidOutput))
        fatal("Full and simple density outputs require different filenames.\n");
    if(full) {
        accumulationOutput=accumulationOpen(path);
        fputs("new_desig,legacy_raw,legacy_noid,fingerprint,angle_nodes,accepted_nodes,angle_leaves,distance_nodes,distance_leaves,negative_second_ranges,singular_nodes,numerical_failures,distance_width,angle_partition_error,range_all_neo,range_all_other,range_unk_neo,range_unk_other,density_all_neo,density_all_other,density_unk_neo,density_unk_other,voronoi_range_all_neo,voronoi_range_all_other,voronoi_range_unk_neo,voronoi_range_unk_other,voronoi_density_all_neo,voronoi_density_all_other,voronoi_density_unk_neo,voronoi_density_unk_other,voronoi_distance_width,voronoi_range_partition_error,density_raw,density_raw_status,density_noid,density_noid_status\n",accumulationOutput);
    }
    if(fnDensityNoidOutput) {
        densityNoidOutput=accumulationOpen(fnDensityNoidOutput);
        fputs("trksub,density_noid\n",densityNoidOutput);
    }
}

// Share validity checks and the exact score formula between both CSV formats.
// Entries 4/5 are All (Raw), 6/7 are Unk (NoID) element-density evidence.
static const char *accumulationValue(d2_accumulation *s,int offset,double *value) {
    if(!s) return "unscored";
    double neo=s->voronoi_total[offset],other=s->voronoi_total[offset+1];
    double total=neo+other;
    if(s->numerical_failures) return "numerical_failure";
    if(!isfinite(neo) || !isfinite(other) || !isfinite(total) || neo<0 || other<0)
        return "invalid_evidence";
    if(total==0) return "no_support";
    *value=100*(neo/total);
    return "ok";
}

static void accumulationScore(d2_accumulation *s,int offset) {
    double value;
    const char *status=accumulationValue(s,offset,&value);
    if(!strcmp(status,"ok")) fprintf(accumulationOutput,",%.17g,%s",value,status);
    else fprintf(accumulationOutput,",,%s",status);
}

// A separate writer also handles recognized tracklets skipped before scoring.
// Trim MPC field padding, retaining any internal designation spaces and quoting.
static void densityNoidWrite(tracklet *tk,d2_accumulation *s) {
    if(!densityNoidOutput) return;
    pthread_mutex_lock(&accumulationMutex);
    int first=0,last=0;
    while(last<12 && tk->desig[last]) last++;
    while(first<last && tk->desig[first]==' ') first++;
    while(last>first && tk->desig[last-1]==' ') last--;
    fputc('"',densityNoidOutput);
    for(int k=first;k<last;k++) {
        if(tk->desig[k]=='"') fputc('"',densityNoidOutput);
        fputc(tk->desig[k],densityNoidOutput);
    }
    double value;
    const char *status=accumulationValue(s,6,&value);
    if(!strcmp(status,"ok")) fprintf(densityNoidOutput,"\",%.17g\n",value);
    else fputs("\",NA\n",densityNoidOutput);
    if(ferror(densityNoidOutput)) accumulationWriteError=1;
    pthread_mutex_unlock(&accumulationMutex);
}

static void accumulationWrite(tracklet *tk,d2_accumulation *s) {
    if(!accumulationOutput) return;
    pthread_mutex_lock(&accumulationMutex);
    fputc('"',accumulationOutput);
    for(int k=0;k<12 && tk->desig[k];k++) {
        if(tk->desig[k]=='"') fputc('"',accumulationOutput);
        fputc(tk->desig[k],accumulationOutput);
    }
    fprintf(accumulationOutput,"\",%.17g,%.17g,%llu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%.17g,%.17g",
        tk->class[0].rawScore,tk->class[0].noIdScore,(unsigned long long)s->fingerprint,
        s->angle_nodes,s->accepted_nodes,s->angle_leaves,s->distance_nodes,s->distance_leaves,
        s->negative_second_ranges,s->singular_nodes,s->numerical_failures,
        s->distance_width,s->angle_partition_error);
    for(int j=0;j<8;j++) fprintf(accumulationOutput,",%.17g",s->total[j]);
    for(int j=0;j<8;j++) fprintf(accumulationOutput,",%.17g",s->voronoi_total[j]);
    fprintf(accumulationOutput,",%.17g,%.17g",s->voronoi_distance_width,s->voronoi_range_partition_error);
    accumulationScore(s,4);
    accumulationScore(s,6);
    fputc('\n',accumulationOutput);
    if(ferror(accumulationOutput)) accumulationWriteError=1;
    pthread_mutex_unlock(&accumulationMutex);
}

// thread coordination
//-----------------------------------------------------------------------------

int cores;
tracklet **ring;                // ring data structure
int ringFree;                   // number of free trackets
int ringNext;                   // index of next free tracklet

// bounded work queue for true parallel scoring
tracklet **workQueue;
int wqHead, wqTail, wqCount, wqCap;

pthread_mutex_t mQueue = PTHREAD_MUTEX_INITIALIZER;
pthread_mutex_t mRing = PTHREAD_MUTEX_INITIALIZER;

// signaled when work is available in the queue
pthread_cond_t cWorkAvail = PTHREAD_COND_INITIALIZER;

// signaled when a slot opens in the queue
pthread_cond_t cSlotAvail = PTHREAD_COND_INITIALIZER;

// signaled by scoring thread when it returns a token to the ring
// mutex: mRing
// post-condition: ringFree > 0
pthread_cond_t cDone = PTHREAD_COND_INITIALIZER;

// "constant" global data
//-----------------------------------------------------------------------------
// global data that is constant, at least after being initialized, and so
// can be shared by threads.

site siteTable[obscodeNamespaceSize];
int outputLineSize;  // computed once in setup(), used for per-tracklet buffer allocation

/* resetInvalid

reset tracklet struct for processing a new object.

Notes;
   zero the struct, except retain the allocated olist and it's capacity.
   also initialize number lines to 1.  that's all that's needed to indicate
   an invalid observation line.
*/
tracklet *resetInvalid(void) {
    // get a free tk from the ring
    pthread_mutex_lock(&mRing);
    while (ringFree == 0)
        pthread_cond_wait(&cDone, &mRing);
    tracklet *tk = ring[ringNext];
    ringNext = (ringNext + 1) % cores;
    ringFree--;
    pthread_mutex_unlock(&mRing);

    // reset
    int saveObsCap = tk->obsCap;
    observation *saveOlist = tk->olist;
    uint64_t saveRand = tk->rand64;
    perClass *saveClass = tk->class;
    char *saveOutputBuf = tk->outputBuf;
    int saveOutputBufSize = tk->outputBufSize;
    memset(tk, 0, sizeof(tracklet));
    tk->obsCap = saveObsCap;
    tk->olist = saveOlist;
    tk->rand64 = saveRand;
    tk->class = saveClass;
    tk->outputBuf = saveOutputBuf;
    tk->outputBufSize = saveOutputBufSize;
    tk->lines = 1;
    return tk;
}

/* resetValid

reset tracklet struct, intializing with a valid observation.

Notes:
    call for first observation of a tracklet.

    resetInvalid does common initialization chores.
*/
tracklet *resetValid(char *desig, observation *obsp) {
    tracklet *tk = resetInvalid();
    tk->status = UNPROC;
    strncpy(tk->desig, desig, sizeof(tk->desig) - 1);
    tk->desig[sizeof(tk->desig) - 1] = '\0';
    memcpy(tk->olist, obsp, sizeof(observation));
    memset(tk->class, 0, nClassCompute * sizeof(perClass));
    return tk;
}

/* continueValid

call for subsequent observations of a tracklet
*/
void continueValid(tracklet *tk, char *desig, observation *obsp) {
    if (tk->lines == tk->obsCap) {
        tk->obsCap = tk->obsCap < 8 ? 8 : tk->obsCap + tk->obsCap / 2;
        tk->olist = (observation *) realloc(tk->olist,
                                            tk->obsCap * sizeof(observation));
        if (!tk->olist)
            fatal(msgMemory);
    }

    memcpy(tk->olist + tk->lines, obsp, sizeof(observation));
    tk->lines++;
}

void continueInvalid(tracklet *tk) {
    tk->lines++;
}

void fmtScores(tracklet *tk) {
    char *buf = tk->outputBuf;
    int bufSize = tk->outputBufSize;
    // test any --limit
    perClass *cl;
    if (limitSpec) {
        cl = tk->class + limitClass;
        if ((int) ((limitRaw ? cl->rawScore : cl->noIdScore) + .5) < limit) {
            // no output if below limit
            *buf = 0;
            return;
        }
    }
    // build line for atomic write and print results.
    int len = 0;
    if (tk->isAdes) {
        len = snprintf(buf, bufSize, "%s", tk->desig);
    } else {
        len = snprintf(buf, bufSize, "%s", tk->desig + 5);
    }
    if (rms) {
        // we expect 6 new bytes.  more than that means field overflow
        if (snprintf(buf + len, bufSize - len, " %5.2f", tk->rms) != 6)
            strcpy(buf + len, " **.**");
        len += 6;
    }
    if (rmsPrime) {
        // we expect 6 new bytes.  more than that means field overflow
        if (snprintf(buf + len, bufSize - len, " %5.2f", tk->rmsPrime) != 6)
            strcpy(buf + len, " **.**");
        len += 6;
    }

    int c;
    if (classPossible) {
        // specified columns first
        for (c = 0; c < nClassColumns; c++) {
            cl = tk->class + classColumn[c];
            if (raw)
                len +=
                        snprintf(buf + len, bufSize - len, " %3.0f", cl->rawScore);
            if (noid)
                len +=
                        snprintf(buf + len, bufSize - len, " %3.0f", cl->noIdScore);
        }
        // then other possibilities
        for (c = 0; c < D2CLASSES; c++) {
            int cc;
            for (cc = 0; cc < nClassColumns && classColumn[cc] != c; cc++);
            if (cc < nClassColumns)
                continue;               // already in a column
            // else output if possible
            cl = tk->class + c;
            double pScore = noid ? cl->noIdScore : cl->rawScore;
            if (pScore > .5)
                len +=
                        snprintf(buf + len, bufSize - len,
                                 " (%s %.0f)", classAbbr[c], pScore);
            else if (pScore > 0)
                len +=
                        snprintf(buf + len, bufSize - len,
                                 " (%s <1)", classAbbr[c]);

        }
    } else {
        // other possibilities not computed.
        for (c = 0, cl = tk->class; c < nClassCompute; c++, cl++) {
            if (raw)
                len +=
                        snprintf(buf + len, bufSize - len, " %3.0f", cl->rawScore);
            if (noid)
                len +=
                        snprintf(buf + len, bufSize - len, " %3.0f", cl->noIdScore);
        }
    }
}

// ringAdd is called when a tracklet is completed.  it outputs a result
// to stdout and recycles the tracklet struct by returning it to the ring.
void ringAdd(tracklet *tk) {
    // format into per-tracklet buffer — no mutex needed
    fmtScores(tk);

    pthread_mutex_lock(&mRing);
    // puts is not thread safe, so protect it with the ring mutex
    if (tk->outputBuf[0])
        puts(tk->outputBuf);
    ring[(ringNext + ringFree) % cores] = tk;
    ringFree++;
    pthread_cond_signal(&cDone);
    pthread_mutex_unlock(&mRing);
}

/* eval (tracklet method)

evaluate tracklet

handle degenerate cases, compute scores for good tracklets,
and output results.

Notes:
   outputs explanatory text if tracklet cannot be scored for any reason.

   otherwise, calls initTracklet for setup, calls dRange to drive
   computations, then computes, formats, and outputs final scores.
*/
void eval(tracklet *tk) {
    if (tk->status == INVALID) {
        densityNoidWrite(tk,NULL);
        printf("%d lines skipped for %s.\n", tk->lines, tk->desig);
//        snprintf(outputLine, outputLineSize,
//                 "              %d lines skipped.", tk->lines);
        ringAdd(tk);
        return;
    }

    if (tk->status != UNPROC)
        fatal(msgStatus);

    if (tk->isAdes) {
        // NOTE: RICHARD
        // When using ADES, we don't need to do any of the string manipulation.
        // NOTE: isAdes is used in fmtScores(), too, so that the desig is not truncated...
    } else {
        // working with 12 character designation field was expedient so far.
        // now compact it to save output columns:  if 5 character field is
        // non-blank, shift it into 7 character field.
        if (strncmp(tk->desig, "     ", 5)) {
            tk->desig[5] = ' ';
            tk->desig[6] = ' ';
            strncpy(tk->desig + 7, tk->desig, 5);
        }
    }
    if (tk->lines == 1) {
        densityNoidWrite(tk,NULL);
        printf("%s single observation. skipped.\n", strtok(tk->desig, " "));
//        snprintf(outputLine, outputLineSize,
//                 "%s  single observation.  skipped.", tk->desig + 5);
        ringAdd(tk);
        return;
    }

    // select first and last observations
    observation *obsFirst = tk->olist;
    observation *obsLast = obsFirst + tk->lines - 1;

    // sanity check on time
    if (obsLast->mjd < obsFirst->mjd) {
        densityNoidWrite(tk,NULL);
        printf("%s observations out of order.\n", strtok(tk->desig, " "));
//        snprintf(outputLine, outputLineSize,
//                 "%s  observations out of order.", tk->desig + 5);
        ringAdd(tk);
        return;
    }
    // sanity check on movement
    if (obsFirst->ra == obsLast->ra && obsFirst->dec == obsLast->dec) {
        densityNoidWrite(tk,NULL);
        printf("%s tracklet shows no motion.\n", strtok(tk->desig, " "));
//        snprintf(outputLine, outputLineSize,
//                 "%s  tracklet shows no motion.", tk->desig + 5);
        ringAdd(tk);
        return;
    }
    // average whatever magnitudes are there.  default to V=21 if none.
    // this is here rather than d2math.c just to keep d2math.c more general
    // and, as much as practical, not specific to the kind of observations
    // being processed.  code here is specific to the case of typical MPC
    // observations varying in number, often missing magnitudes, and having
    // limiting magnitude around 21.
    double msum = 0;
    int mcount = 0;

    for (int i = 0; i < tk->lines; i++)
        if (obsFirst[i].vmag > 0.) {
            msum += obsFirst[i].vmag;
            mcount++;
        }

    tk->vmag = mcount > 0 ? msum / mcount : 21.;

    // enqueue onto work queue
    pthread_mutex_lock(&mQueue);
    while (wqCount == wqCap)
        pthread_cond_wait(&cSlotAvail, &mQueue);
    workQueue[wqTail] = tk;
    wqTail = (wqTail + 1) % wqCap;
    wqCount++;
    pthread_cond_signal(&cWorkAvail);
    pthread_mutex_unlock(&mQueue);
}

void *scoreStaged(void *id) {
    while (1) {
        pthread_mutex_lock(&mQueue);
        while (wqCount == 0)
            pthread_cond_wait(&cWorkAvail, &mQueue);

        tracklet *tk = workQueue[wqHead];
        wqHead = (wqHead + 1) % wqCap;
        wqCount--;
        pthread_cond_signal(&cSlotAvail);
        pthread_mutex_unlock(&mQueue);

        // do math, not holding any mutex
        if (repeatable)
            tk->rand64 = 3;

        d2_accumulation experiment;
        if(accumulationOutput || densityNoidOutput) {
            memset(&experiment,0,sizeof(experiment));experiment.weighted=1;
            tk->accumulation=&experiment;
        }
        score(tk);
        if(accumulationOutput || densityNoidOutput) {
            accumulationWrite(tk,&experiment);
            densityNoidWrite(tk,&experiment);
            tk->accumulation=NULL;
        }
        ringAdd(tk);
    }
    return NULL;
}

void readAdes(char *fnObs) {

    tracklet *tk = parse_ades(fnObs);
    tk->isAdes = 1;

    eval(tk);

    // wait for work queue to drain
    pthread_mutex_lock(&mQueue);
    while (wqCount > 0)
        pthread_cond_wait(&cSlotAvail, &mQueue);
    pthread_mutex_unlock(&mQueue);

    // wait for all jobs to finish
    pthread_mutex_lock(&mRing);
    while (ringFree < cores)
        pthread_cond_wait(&cDone, &mRing);
    pthread_mutex_unlock(&mRing);

}

void readMPC80(char *fnObs) {

    char *obsFnPrint = strcmp(fnObs, "-") ? fnObs : "stdin";
    FILE *fobs = strcmp(fnObs, "-") ? fopen(fnObs, "r") // test that file can be opened
                                    : stdin;
    if (!fobs)
        fatal1(msgOpen, obsFnPrint);

    if (!fgets(line, LINE_SIZE, fobs)) { // test that file can be read
        // no data is not an error, just issue message and exit.
        // this is important for the web service.  errors from digest2 turn into
        // status 500s or similar because error conditions are out of the user's
        // control and so are not reported to the user.
        if (feof(fobs)) {
            fclose(fobs);
            puts("\nNo input data.");
            exit(0);
        }
        fatal1(msgRead, obsFnPrint); // anything else is a problem
    }

    // a little more setup to prime the main loop
    observation obs1;

    tracklet *tk = parseMpc80(line, &obs1)
                   ? resetValid(line, &obs1) : resetInvalid();

    // main loop
    // loops line by line over the obs file...
    while (fgets(line, LINE_SIZE, fobs)) {
        _Bool pGood;
        if (line[14] == 's') {
            if (tk->lines && parseMpcSat(line, tk->olist + tk->lines - 1))
                continue;
            pGood = 0;
        }
        if (line[14] == 'v') {
            if (tk->lines && parseMpcRoving(line, tk->olist + tk->lines - 1))
                continue;
            pGood = 0;
        } else {
            pGood = parseMpc80(line, &obs1);
        }

        if (pGood)
            if (tk->status == INVALID || strcmp(line, tk->desig)) {
                eval(tk);
                tk = resetValid(line, &obs1);
            } else {
                continueValid(tk, line, &obs1);
            }
        else if (tk->status == INVALID) {
            continueInvalid(tk);
        } else {
            eval(tk);
            tk = resetInvalid();
        }

    }

    eval(tk);
    fclose(fobs);

    // wait for work queue to drain
    pthread_mutex_lock(&mQueue);
    while (wqCount > 0)
        pthread_cond_wait(&cSlotAvail, &mQueue);
    pthread_mutex_unlock(&mQueue);

    // wait for all jobs to finish
    pthread_mutex_lock(&mRing);
    while (ringFree < cores)
        pthread_cond_wait(&cDone, &mRing);
    pthread_mutex_unlock(&mRing);

}

/* Performs some setup, common to both readMPC and readADES */
void setup(char *fnObs) {
    // read model
    if (fnObs) {
        if (modelSpec) {
            // fast path using binary model file only. no csv checks.
            mustReadModel();
        } else {
            mustReadModelStatCSV();   // with model/csv caching logic
        }
    } else if (modelSpec) {
        // generate model only, no computations
        struct stat csv;
        mustReadCSV(&csv);
        writeModel(&csv);
    }

    // similar logic for obscode dat
    if (fnObs) {
        if (ocdSpec) {
            mustReadOCD();
        } else {
            mustReadGetOCD();         // with caching logic
        }
    } else if (ocdSpec) {
        // get obscode dat only, no need to read it.
        getOCD();
    }

    if (!fnObs) {
        exit(0);                    // just generating model or getting obscode dat.
    }

    // three more that set up globals and terminate on error
    initGlobals();

    // default configuration
    classPossible = 1;
    nClassColumns = 4;
    classColumn[0] = 0;           // MPC interesting.  see d2model.c
    classColumn[1] = 1;           // neo
    classColumn[2] = 2;           // n22
    classColumn[3] = 3;           // n18
    for (nClassCompute = 0; nClassCompute < D2CLASSES; nClassCompute++)
        classCompute[nClassCompute] = nClassCompute;
    headings = 1;
    rms = 1;
    rmsPrime = 0;
//    useThreshold = 0;
    raw = 0;
    noid = 1;

    readConfig();                 // configures globals and terminates on error

    // for --limit, validate that option is configured
    if (limitSpec) {
        for (int i = 0;; i++) {
            if (i == nClassCompute)
                fatal(msgLimitClassNotConfig);
            if (classCompute[i] == limitClass)
                break;
        }
        if (limitRaw ? !raw : !noid)
            fatal(msgLimitScoreNotConfig);
    }
    accumulationSetup();

    // thread setup
    if (!cpuSpec)
        cores = sysconf(_SC_NPROCESSORS_CONF);
    if (cores <= 0)
        cores = 1;
    else if (cores > 1024)
        cores = 1024;
    ringFree = cores;
    if (!(ring = malloc(sizeof(tracklet *) * cores)))
        fatal(msgMemory);

    // work queue setup
    wqCap = cores;
    wqHead = wqTail = wqCount = 0;
    if (!(workQueue = malloc(sizeof(tracklet *) * wqCap)))
        fatal(msgMemory);

    pthread_t *thPool;
    if (!(thPool = malloc(sizeof(pthread_t) * cores)))
        fatal(msgMemory);

    pthread_attr_t attr;
    pthread_attr_init(&attr);
    // neophyte code:  the program seems to work with any non-negative
    // stack size, right down to zero.  default is 10M?  anyway, even with
    // recursive functions in d2math.c, seems even a single 4K page would do.
    pthread_attr_setstacksize(&attr, 8192);
    // and, I hear you're supposed to do this, even though it seems to be
    // the default.
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_JOINABLE);

    // per-thread tracklet setup
    //
    // also note here are the elements that must be preserved to recycle a
    // a tracklet structure.  see resetValid, resetInvalid.
    for (int th = 0; th < cores; th++) {
        if (pthread_create(thPool + th, &attr, scoreStaged, NULL))
            fatal(msgThread);

        tracklet *tk = (tracklet *) calloc(1, sizeof(tracklet));
        if (!tk)
            fatal(msgMemory);
        // per-thread LCG setup.  I think NAG needs an odd number for a seed.
        // see additional notes in d2math.c
        tk->rand64 = 2 * (rand() / 2) + 1;
        tk->obsCap = 5;
        tk->olist = (observation *) malloc(tk->obsCap * sizeof(observation));
        if (!tk->olist)
            fatal(msgMemory);
        ring[th] = tk;
        tk->class = (perClass *) calloc(nClassCompute, sizeof(perClass));
        if (!tk->class)
            fatal(msgMemory);
    }

    // column headings, delayed until now to avoid printing column headings
    // only to terminate with an error message if some initialization fails
    if (headings) {
        int c;
        // heading line 1
        if (raw && noid && nClassColumns) {
            printf("-------");
            if (rms)
                printf("  ----");
            for (c = 0; c < nClassColumns; c++)
                printf("   %3.3s  ", classAbbr[classColumn[c]]);
            puts(classPossible ? " ---------------" : "");
        }
        // heading line 2
        printf("Desig. ");
        if (rms)
            printf("   RMS");
        if (rmsPrime)
            printf("  RMS'");
        for (c = 0; c < nClassColumns; c++)
            if (raw && noid)
                printf(" Raw NID");
            else
                printf(" %3.3s", classAbbr[classColumn[c]]);
        puts(classPossible
             ? nClassColumns ? " Other Possibilities" : " Possibilities" : "");
    }

    outputLineSize = 13 + (nClassColumns) * 14;
    if (classPossible)
        outputLineSize += (D2CLASSES - nClassColumns) * 9;
    outputLineSize += 16;  // safety margin

    // allocate per-tracklet output buffers
    for (int th = 0; th < cores; th++) {
        ring[th]->outputBufSize = outputLineSize;
        ring[th]->outputBuf = malloc(outputLineSize);
        if (!ring[th]->outputBuf)
            fatal(msgMemory);
        ring[th]->outputBuf[0] = 0;
    }
}

/* main
-------------------------------------------------------------------------------
process MPC 80 column or ADES (XML) observation records and output scores to stdout
specify file to process on command line
*/

int main(int argc, char** argv) {

    char* fnObs = parseCl(argc, argv);

    // if no file specified, just generate model
    if (fnObs == NULL) {
        setup(fnObs);
        return 0;
    }

    // Regular setup stuff (once, before processing any files)
    setup(fnObs);

    // Process each input file.  getopt_long leaves optind pointing at
    // the first non-option arg (the first filename).
    extern int optind;
    for (int fi = optind; fi < argc; fi++) {
        fnObs = argv[fi];

        // Determine format from file extension
        char *extension = strrchr(fnObs, '.');
        if (extension != NULL)
            extension++;

        _Bool xml = (extension != NULL && strcmp(extension, "xml") == 0);

        if (xml) {
            readAdes(fnObs);
        } else {
            readMPC80(fnObs);
        }
    }

    int densityWriteFailed=accumulationWriteError;
    if(accumulationOutput && fclose(accumulationOutput)) densityWriteFailed=1;
    if(densityNoidOutput && fclose(densityNoidOutput)) densityWriteFailed=1;
    if(densityWriteFailed) {
        fputs("Failed writing density output.\n",stderr);return 1;
    }
    return 0;
}