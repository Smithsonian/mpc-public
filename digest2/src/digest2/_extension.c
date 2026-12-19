// _extension.c
//
// Public domain.
//
// CPython C extension module bridging the d2lib C library API to Python.
// Compiled as digest2._extension.

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <limits.h>
#include "d2lib.h"

// --- Module state ---

static int module_initialized = 0;

// --- Python-callable functions ---

static PyObject *py_init(PyObject *self, PyObject *args) {
    const char *model_path;
    const char *obscodes_path;

    if (!PyArg_ParseTuple(args, "ss", &model_path, &obscodes_path))
        return NULL;

    int rc = d2_init(model_path, obscodes_path);
    if (rc != D2_OK) {
        const char *msg;
        switch (rc) {
            case D2_ERR_MODEL:    msg = "Failed to load population model"; break;
            case D2_ERR_OBSCODES: msg = "Failed to load observatory codes file"; break;
            case D2_ERR_MEMORY:   msg = "Memory allocation failed"; break;
            default:              msg = "Unknown initialization error"; break;
        }
        PyErr_SetString(PyExc_RuntimeError, msg);
        return NULL;
    }

    module_initialized = 1;
    Py_RETURN_NONE;
}

static PyObject *py_cleanup(PyObject *self, PyObject *noargs) {
    d2_cleanup();
    module_initialized = 0;
    Py_RETURN_NONE;
}

static PyObject *py_is_initialized(PyObject *self, PyObject *noargs) {
    return PyBool_FromLong(d2_is_initialized());
}

// --- Shared helpers for observation and class parsing ---

// Parse a Python list of observation tuples/dicts into a C array.
// Returns allocated d2_observation array, or NULL with Python exception set.
static d2_observation *parse_obs_list(PyObject *obs_list, Py_ssize_t n_obs) {
    d2_observation *obs = (d2_observation *)calloc(n_obs, sizeof(d2_observation));
    if (!obs) {
        PyErr_NoMemory();
        return NULL;
    }

    for (Py_ssize_t i = 0; i < n_obs; i++) {
        PyObject *item = PyList_GetItem(obs_list, i);
        if (!PyTuple_Check(item) && !PyDict_Check(item)) {
            free(obs);
            PyErr_SetString(PyExc_TypeError,
                            "Each observation must be a tuple or dict");
            return NULL;
        }

        if (PyTuple_Check(item)) {
            // Tuple format: (mjd, ra_rad, dec_rad, vmag, site_int, rmsRA, rmsDec)
            // Optional 8th element: spacebased (int)
            // Optional 9th-11th elements: earth_obs x, y, z (AU, geocentric)
            Py_ssize_t tlen = PyTuple_Size(item);
            if (tlen < 5) {
                free(obs);
                PyErr_SetString(PyExc_ValueError,
                    "Observation tuple must have at least 5 elements: "
                    "(mjd, ra_rad, dec_rad, vmag, site_int)");
                return NULL;
            }
            obs[i].mjd  = PyFloat_AsDouble(PyTuple_GetItem(item, 0));
            obs[i].ra   = PyFloat_AsDouble(PyTuple_GetItem(item, 1));
            obs[i].dec  = PyFloat_AsDouble(PyTuple_GetItem(item, 2));
            obs[i].vmag = PyFloat_AsDouble(PyTuple_GetItem(item, 3));
            obs[i].site = (int)PyLong_AsLong(PyTuple_GetItem(item, 4));
            if (tlen > 5)
                obs[i].rmsRA = PyFloat_AsDouble(PyTuple_GetItem(item, 5));
            if (tlen > 6)
                obs[i].rmsDec = PyFloat_AsDouble(PyTuple_GetItem(item, 6));
            if (tlen > 7)
                obs[i].spacebased = (int)PyLong_AsLong(PyTuple_GetItem(item, 7));
            if (tlen > 10) {
                obs[i].earth_obs[0] = PyFloat_AsDouble(PyTuple_GetItem(item, 8));
                obs[i].earth_obs[1] = PyFloat_AsDouble(PyTuple_GetItem(item, 9));
                obs[i].earth_obs[2] = PyFloat_AsDouble(PyTuple_GetItem(item, 10));
            }
        } else {
            // Dict format with keys: mjd, ra, dec, vmag, site, rmsRA, rmsDec,
            // spacebased, earth_obs
            PyObject *val;
            val = PyDict_GetItemString(item, "mjd");
            if (!val) { free(obs); PyErr_SetString(PyExc_KeyError, "mjd"); return NULL; }
            obs[i].mjd = PyFloat_AsDouble(val);

            val = PyDict_GetItemString(item, "ra");
            if (!val) { free(obs); PyErr_SetString(PyExc_KeyError, "ra"); return NULL; }
            obs[i].ra = PyFloat_AsDouble(val);

            val = PyDict_GetItemString(item, "dec");
            if (!val) { free(obs); PyErr_SetString(PyExc_KeyError, "dec"); return NULL; }
            obs[i].dec = PyFloat_AsDouble(val);

            val = PyDict_GetItemString(item, "vmag");
            obs[i].vmag = val ? PyFloat_AsDouble(val) : 0.0;

            val = PyDict_GetItemString(item, "site");
            if (!val) { free(obs); PyErr_SetString(PyExc_KeyError, "site"); return NULL; }
            obs[i].site = (int)PyLong_AsLong(val);

            val = PyDict_GetItemString(item, "rmsRA");
            obs[i].rmsRA = val ? PyFloat_AsDouble(val) : 0.0;

            val = PyDict_GetItemString(item, "rmsDec");
            obs[i].rmsDec = val ? PyFloat_AsDouble(val) : 0.0;

            val = PyDict_GetItemString(item, "spacebased");
            obs[i].spacebased = val ? (int)PyLong_AsLong(val) : 0;

            // Optional "earth_obs": sequence of 3 floats (AU, geocentric)
            val = PyDict_GetItemString(item, "earth_obs");
            if (val) {
                if (!PySequence_Check(val) || PySequence_Size(val) != 3) {
                    free(obs);
                    PyErr_SetString(PyExc_ValueError,
                        "earth_obs must be a sequence of 3 floats");
                    return NULL;
                }
                for (int k = 0; k < 3; k++) {
                    PyObject *comp = PySequence_GetItem(val, k);
                    if (!comp) { free(obs); return NULL; }
                    obs[i].earth_obs[k] = PyFloat_AsDouble(comp);
                    Py_DECREF(comp);
                }
            }
        }

        if (PyErr_Occurred()) {
            free(obs);
            return NULL;
        }
    }

    return obs;
}

// Parse a Python list of class indices into a C array with bounds validation.
// Sets *n_classes_out to the number of classes.
// Returns allocated int array (caller must free), or NULL.
// When NULL is returned:
//   - If PyErr_Occurred() is true, an error was raised (caller should propagate).
//   - If PyErr_Occurred() is false, classes_obj was None or empty (means "all classes").
static int *parse_class_filter(PyObject *classes_obj, int *n_classes_out) {
    *n_classes_out = 0;

    if (classes_obj == Py_None || !PyList_Check(classes_obj))
        return NULL;

    int n = (int)PyList_Size(classes_obj);
    if (n <= 0)
        return NULL;

    if (n > D2CLASSES) {
        PyErr_Format(PyExc_ValueError,
            "Too many classes (%d > %d maximum)", n, D2CLASSES);
        return NULL;
    }

    int *indices = (int *)malloc(n * sizeof(int));
    if (!indices) {
        PyErr_NoMemory();
        return NULL;
    }

    for (int i = 0; i < n; i++) {
        indices[i] = (int)PyLong_AsLong(PyList_GetItem(classes_obj, i));
        if (PyErr_Occurred()) {
            free(indices);
            return NULL;
        }
        if (indices[i] < 0 || indices[i] >= D2CLASSES) {
            free(indices);
            PyErr_Format(PyExc_ValueError,
                "Class index %d out of range [0, %d)", indices[i], D2CLASSES);
            return NULL;
        }
    }

    *n_classes_out = n;
    return indices;
}

// Raise a RuntimeError for a d2_result status code.
static void raise_scoring_error(int status) {
    const char *msg;
    switch (status) {
        case D2_ERR_INPUT:  msg = "Invalid input (need >=2 obs with motion and time span)"; break;
        case D2_ERR_MEMORY: msg = "Memory allocation failed"; break;
        case D2_ERR_NOINIT: msg = "Library not initialized"; break;
        default:            msg = "Scoring error"; break;
    }
    PyErr_SetString(PyExc_RuntimeError, msg);
}

// --- Scoring functions ---

static int add_float_item(PyObject *dict, const char *key, double value) {
    PyObject *obj = PyFloat_FromDouble(value);
    if (!obj) return -1;
    if (PyDict_SetItemString(dict, key, obj) < 0) {
        Py_DECREF(obj);
        return -1;
    }
    Py_DECREF(obj);
    return 0;
}

static int add_int_item(PyObject *dict, const char *key, int value) {
    PyObject *obj = PyLong_FromLong(value);
    if (!obj) return -1;
    if (PyDict_SetItemString(dict, key, obj) < 0) {
        Py_DECREF(obj);
        return -1;
    }
    Py_DECREF(obj);
    return 0;
}

static int add_score_lists(PyObject *dict, const double *raw_scores,
                           const double *noid_scores) {
    PyObject *raw_list = PyList_New(D2CLASSES);
    PyObject *noid_list = PyList_New(D2CLASSES);
    if (!raw_list || !noid_list) {
        Py_XDECREF(raw_list);
        Py_XDECREF(noid_list);
        return -1;
    }

    for (int i = 0; i < D2CLASSES; i++) {
        PyObject *raw_val = PyFloat_FromDouble(raw_scores[i]);
        PyObject *noid_val = PyFloat_FromDouble(noid_scores[i]);
        if (!raw_val || !noid_val) {
            Py_XDECREF(raw_val);
            Py_XDECREF(noid_val);
            Py_DECREF(raw_list);
            Py_DECREF(noid_list);
            return -1;
        }
        PyList_SET_ITEM(raw_list, i, raw_val);
        PyList_SET_ITEM(noid_list, i, noid_val);
    }

    if (PyDict_SetItemString(dict, "raw_scores", raw_list) < 0 ||
        PyDict_SetItemString(dict, "noid_scores", noid_list) < 0) {
        Py_DECREF(raw_list);
        Py_DECREF(noid_list);
        return -1;
    }

    Py_DECREF(raw_list);
    Py_DECREF(noid_list);
    return 0;
}

static PyObject *build_trial_orbits_list(const d2_result_ext *ext) {
    PyObject *orbits_list = PyList_New(ext->n_orbits);
    if (!orbits_list) return NULL;

    for (int i = 0; i < ext->n_orbits; i++) {
        const d2_trial_orbit *orb = &ext->orbits[i];
        PyObject *tup = Py_BuildValue("(ddddddiiiii)",
            orb->q, orb->e, orb->i, orb->H,
            orb->d, orb->an,
            orb->iq, orb->ie, orb->ii, orb->ih,
            orb->new_tag);
        if (!tup) {
            Py_DECREF(orbits_list);
            return NULL;
        }
        PyList_SET_ITEM(orbits_list, i, tup);
    }
    return orbits_list;
}

static PyObject *py_score_common(PyObject *args, int collect_orbits) {
    PyObject *obs_list;
    PyObject *classes_obj = Py_None;
    int is_ades = 0;
    d2_observation *obs = NULL;
    int *class_indices = NULL;
    int n_classes = 0;
    PyObject *result = NULL;
    PyObject *orbits_list = NULL;
    d2_result res;
    d2_result_ext ext;
    int status;

    memset(&res, 0, sizeof(res));
    memset(&ext, 0, sizeof(ext));

    if (!PyArg_ParseTuple(args, "O|Oi", &obs_list, &classes_obj, &is_ades))
        return NULL;

    if (!module_initialized) {
        PyErr_SetString(PyExc_RuntimeError,
                        "digest2 not initialized. Call init() first.");
        return NULL;
    }

    if (!PyList_Check(obs_list)) {
        PyErr_SetString(PyExc_TypeError, "observations must be a list");
        return NULL;
    }

    Py_ssize_t n_obs = PyList_Size(obs_list);
    if (n_obs < 2) {
        PyErr_SetString(PyExc_ValueError,
                        "At least 2 observations required");
        return NULL;
    }

    // Parse observations
    obs = parse_obs_list(obs_list, n_obs);
    if (!obs) goto cleanup;

    // Parse classes filter (with bounds validation)
    class_indices = parse_class_filter(classes_obj, &n_classes);
    if (PyErr_Occurred()) {
        goto cleanup;
    }

    // Release the GIL during scoring — the C scoring engine is thread-safe
    // (each call operates on its own tracklet with per-tracklet class filter).
    if (collect_orbits) {
        Py_BEGIN_ALLOW_THREADS
        ext = d2_score_observations_ext(obs, (int)n_obs, class_indices, n_classes, is_ades);
        Py_END_ALLOW_THREADS
        status = ext.base.status;
    } else {
        Py_BEGIN_ALLOW_THREADS
        res = d2_score_observations(obs, (int)n_obs, class_indices, n_classes, is_ades);
        Py_END_ALLOW_THREADS
        status = res.status;
    }

    if (status != D2_OK) {
        raise_scoring_error(status);
        goto cleanup;
    }

    result = PyDict_New();
    if (!result) goto cleanup;

    if (collect_orbits) {
        if (add_score_lists(result, ext.base.raw_scores, ext.base.noid_scores) < 0 ||
            add_float_item(result, "rms", ext.base.rms) < 0 ||
            add_float_item(result, "rms_prime", ext.base.rms_prime) < 0 ||
            add_int_item(result, "n_orbits", ext.n_orbits) < 0) {
            goto cleanup;
        }

        orbits_list = build_trial_orbits_list(&ext);
        if (!orbits_list) goto cleanup;
        if (PyDict_SetItemString(result, "trial_orbits", orbits_list) < 0) {
            goto cleanup;
        }
    } else {
        if (add_score_lists(result, res.raw_scores, res.noid_scores) < 0 ||
            add_float_item(result, "rms", res.rms) < 0 ||
            add_float_item(result, "rms_prime", res.rms_prime) < 0) {
            goto cleanup;
        }
    }

cleanup:
    free(obs);
    free(class_indices);
    if (collect_orbits) {
        d2_free_result_ext(&ext);
    }
    Py_XDECREF(orbits_list);
    if (PyErr_Occurred()) {
        Py_XDECREF(result);
        return NULL;
    }
    return result;
}

static PyObject *py_score(PyObject *self, PyObject *args) {
    (void)self;
    return py_score_common(args, 0);
}

static PyObject *py_score_orbits(PyObject *self, PyObject *args) {
    (void)self;
    return py_score_common(args, 1);
}

static PyObject *py_configure(PyObject *self, PyObject *args, PyObject *kwargs) {
    static char *kwlist[] = {"obserr", "repeatable", "no_threshold",
                             "site_errors", NULL};
    double obserr = -1.0;
    int repeatable_flag = -1;
    int no_threshold_flag = -1;
    PyObject *site_errors = NULL;

    if (!PyArg_ParseTupleAndKeywords(args, kwargs, "|diiO", kwlist,
                                     &obserr, &repeatable_flag,
                                     &no_threshold_flag, &site_errors))
        return NULL;

    if (obserr >= 0.0) {
        d2_set_default_obserr(obserr);
    }

    if (repeatable_flag >= 0) {
        d2_set_repeatable(repeatable_flag);
    }

    if (no_threshold_flag >= 0) {
        d2_set_no_threshold(no_threshold_flag);
    }

    if (site_errors && PyDict_Check(site_errors)) {
        PyObject *key, *value;
        Py_ssize_t pos = 0;
        while (PyDict_Next(site_errors, &pos, &key, &value)) {
            int site_idx;
            if (PyUnicode_Check(key)) {
                const char *code = PyUnicode_AsUTF8(key);
                site_idx = d2_parse_obscode(code);
            } else {
                site_idx = (int)PyLong_AsLong(key);
            }
            if (site_idx < 0) {
                PyErr_SetString(PyExc_ValueError, "Invalid observatory code");
                return NULL;
            }
            double err = PyFloat_AsDouble(value);
            if (PyErr_Occurred()) return NULL;
            d2_set_site_obserr(site_idx, err);
        }
    }

    Py_RETURN_NONE;
}

static PyObject *py_parse_obscode(PyObject *self, PyObject *args) {
    const char *code;
    if (!PyArg_ParseTuple(args, "s", &code))
        return NULL;

    int idx = d2_parse_obscode(code);
    if (idx < 0) {
        PyErr_SetString(PyExc_ValueError, "Invalid observatory code");
        return NULL;
    }
    return PyLong_FromLong(idx);
}

static PyObject *py_get_classes(PyObject *self, PyObject *noargs) {
    int n = d2_get_class_count();
    PyObject *list = PyList_New(n);
    if (!list) return NULL;

    for (int i = 0; i < n; i++) {
        PyObject *tup = Py_BuildValue("(ss)",
            d2_get_class_abbr(i),
            d2_get_class_name(i));
        if (!tup) {
            Py_DECREF(list);
            return NULL;
        }
        PyList_SET_ITEM(list, i, tup);
    }
    return list;
}

static PyObject *py_score_accumulation(PyObject *self, PyObject *args) {
    PyObject *list;
    int is_ades = 0, weighted = 1;
    const char *trace_path = NULL;
    if (!PyArg_ParseTuple(args, "O|iiz", &list, &is_ades, &weighted, &trace_path))
        return NULL;
    if (!module_initialized) {
        PyErr_SetString(PyExc_RuntimeError, "digest2 not initialized");
        return NULL;
    }
    if (!PyList_Check(list) || PyList_Size(list) < 2 || PyList_Size(list) > INT_MAX) {
        PyErr_SetString(PyExc_ValueError, "Need a list of 2..INT_MAX observations");
        return NULL;
    }
    d2_observation *obs = parse_obs_list(list, PyList_Size(list));
    if (!obs)
        return NULL;
    d2_accumulation acc;
    memset(&acc, 0, sizeof(acc));
    acc.weighted = weighted != 0;
    if (trace_path) {
        acc.trace = fopen(trace_path, "w");
        if (!acc.trace) {
            free(obs);
            return PyErr_SetFromErrnoWithFilename(PyExc_OSError, trace_path);
        }
    }
    d2_result base = d2_score_observations_accum(obs, (int)PyList_Size(list), is_ades, &acc);
    free(obs);
    int trace_error = 0;
    if (acc.trace) {
        trace_error = ferror(acc.trace);
        if (fclose(acc.trace))
            trace_error = 1;
    }
    if (trace_error) {
        PyErr_SetString(PyExc_OSError, "Failed writing accumulation trace");
        return NULL;
    }
    if (base.status != D2_OK) {
        raise_scoring_error(base.status);
        return NULL;
    }
    PyObject *result = Py_BuildValue("{s:K,s:k,s:k,s:k,s:k,s:k,s:k,s:k,s:k,s:d,s:d,s:d}",
        "fingerprint", (unsigned long long)acc.fingerprint,
        "angle_nodes", acc.angle_nodes, "accepted_nodes", acc.accepted_nodes,
        "angle_leaves", acc.angle_leaves, "distance_nodes", acc.distance_nodes,
        "distance_leaves", acc.distance_leaves, "negative_second_ranges", acc.negative_second_ranges,
        "singular_nodes", acc.singular_nodes, "numerical_failures", acc.numerical_failures,
        "voronoi_distance_width", acc.voronoi_distance_width,
        "voronoi_range_partition_error", acc.voronoi_range_partition_error, "rms", base.rms);
    if (!result)
        return NULL;
    if (add_score_lists(result, base.raw_scores, base.noid_scores) < 0) {
        Py_DECREF(result);
        return NULL;
    }
    PyObject *evidence = Py_BuildValue("[dddd]", acc.voronoi_total[0], acc.voronoi_total[1],
                                     acc.voronoi_total[2], acc.voronoi_total[3]);
    if (!evidence || PyDict_SetItemString(result, "voronoi_evidence", evidence) < 0) {
        Py_XDECREF(evidence);
        Py_DECREF(result);
        return NULL;
    }
    Py_DECREF(evidence);
    const char *names[] = {"density_raw", "density_noid"};
    const char *statuses[] = {"density_raw_status", "density_noid_status"};
    for (int j = 0; j < 2; j++) {
        double score;
        const char *status = d2_accumulation_value(&acc, 2 * j, &score);
        PyObject *value = Py_None;
        if (!strcmp(status, "ok"))
            value = PyFloat_FromDouble(score);
        else
            Py_INCREF(value);
        PyObject *state = PyUnicode_FromString(status);
        if (!value || !state || PyDict_SetItemString(result, names[j], value) < 0 ||
            PyDict_SetItemString(result, statuses[j], state) < 0) {
            Py_XDECREF(value);
            Py_XDECREF(state);
            Py_DECREF(result);
            return NULL;
        }
        Py_DECREF(value);
        Py_DECREF(state);
    }
    return result;
}

// --- Module definition ---

static PyMethodDef methods[] = {
    {"score_accumulation",py_score_accumulation,METH_VARARGS,
     "score_accumulation(observations,is_ades=0,weighted=1,trace_path=None) -> dict\n"
     "Private verification API: unchanged NEO-only trials and all-probe element-density scores."},
    {"init",
    py_init,
    METH_VARARGS,
     "init(model_path, obscodes_path)\n"
     "Initialize digest2 with model and observatory data.\n"
     "model_path can be a CSV (.csv) or binary model file."},
    {"cleanup",
    py_cleanup,
    METH_NOARGS,
     "cleanup()\nRelease resources."},
    {"is_initialized",
    py_is_initialized,
    METH_NOARGS,
     "is_initialized() -> bool\nCheck if digest2 is initialized."},
    {"score",
    py_score,
    METH_VARARGS,
     "score(observations, classes=None, is_ades=0) -> dict\n"
     "Score a tracklet. observations is a list of tuples or dicts.\n"
     "Tuple format: (mjd, ra_rad, dec_rad, vmag, site_int[, rmsRA, rmsDec,\n"
     "spacebased, earth_obs_x, earth_obs_y, earth_obs_z])\n"
     "Returns dict with 'raw_scores', 'noid_scores', 'rms', 'rms_prime'."},
    {"score_orbits",
    py_score_orbits,
    METH_VARARGS,
     "score_orbits(observations, classes=None, is_ades=0) -> dict\n"
     "Score a tracklet and collect trial orbits. Same as score() but also\n"
     "returns 'trial_orbits' (list of tuples) and 'n_orbits' (int).\n"
     "Each orbit tuple: (q, e, i, H, d, an, iq, ie, ii, ih, new_tag)."},
    {"configure",
    (PyCFunction)py_configure,
    METH_VARARGS | METH_KEYWORDS,
     "configure(obserr=None, repeatable=None, no_threshold=None, site_errors=None)\n"
     "Set scoring configuration."},
    {"parse_obscode",
    py_parse_obscode,
    METH_VARARGS,
     "parse_obscode(code) -> int\nConvert 3-char MPC obscode to integer index."},
    {"get_classes",
    py_get_classes,
    METH_NOARGS,
     "get_classes() -> list of (abbr, name) tuples for all orbit classes."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT,
    "_extension",
    "Low-level C extension for digest2 orbit classification.",
    -1,
    methods
};

PyMODINIT_FUNC PyInit__extension(void) {
    return PyModule_Create(&moduledef);
}
