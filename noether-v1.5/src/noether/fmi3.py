"""Noether v1.5.0 — FMI 3.0.2 ABI-Compliant Co-Simulation Export & .fmu Packaging.

Wraps the freestanding Noether HIL C99 API (`nth_hil_<H>_*`) in the standard
FMI 3.0.2 Co-Simulation C API (`fmi3GetVersion`, `fmi3SetDebugLogging`,
12-argument `fmi3InstantiateCoSimulation`, `fmi3EnterInitializationMode`,
`fmi3ExitInitializationMode`, `fmi3EnterConfigurationMode`,
`fmi3ExitConfigurationMode`, `fmi3EnterEventMode`, `fmi3UpdateDiscreteStates`,
8-argument `fmi3DoStep`, `fmi3GetFloat64`, `fmi3SetFloat64`, `fmi3GetFloat32`,
`fmi3SetFloat32`, `fmi3GetInt32`, `fmi3Reset`, `fmi3Terminate`,
`fmi3FreeInstance`), compiles a shared library into `binaries/<platform>/`,
and packages a standard `.fmu` ZIP archive.
"""
from __future__ import annotations
import os
from pathlib import Path
import platform
import re
import subprocess
from typing import Any, Tuple
from xml.sax.saxutils import escape
import zipfile
from .ast_nodes import FloatLit, IntLit, UnaryOp, UnitAnnotExpr
from .codegen_c import generate_embedded_hil, generate_embedded_hil_header
from .diagnostics import NoetherError
from .ir import NIRModule

FMI3_SPEC_VERSION = "3.0.2"


def _select_primary_hybrid(nir: NIRModule):
    if not nir.hybrids:
        raise NoetherError("CodegenError", "FMI 3.0.2 export requires at least one `hybrid` system declaration.")
    return nir.hybrids[0]


def _sanitize_c_stem(stem: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_]", "_", stem)
    if not clean or clean[0].isdigit():
        clean = f"nth_{clean}"
    return clean


def _eval_default_si_value(expr: Any) -> float:
    """Evaluate constant default expressions on hybrid params/inputs for XML `start` attributes."""
    if isinstance(expr, (int, float)):
        return float(expr)
    if isinstance(expr, (FloatLit, IntLit)):
        return float(expr.value)
    if isinstance(expr, UnitAnnotExpr):
        inner = getattr(expr, "expr", None)
        return _eval_default_si_value(inner)
    if isinstance(expr, UnaryOp):
        v = _eval_default_si_value(expr.operand)
        return -v if expr.op == "-" else v
    return 0.0


def _fmi3_platform_tuple() -> Tuple[str, str]:
    """Return FMI 3.0.2 platform directory name and shared-library extension."""
    sys_name = platform.system().lower()
    mach = platform.machine().lower()
    if mach in ("amd64", "x86_64"):
        arch = "x86_64"
    elif mach in ("arm64", "aarch64"):
        arch = "aarch64"
    else:
        arch = mach
    if sys_name == "darwin":
        return f"{arch}-darwin", ".dylib"
    if sys_name == "windows":
        return f"{arch}-windows", ".dll"
    return f"{arch}-linux", ".so"


def _instantiation_token(hybrid_name: str) -> str:
    return f"{{noether-v1.5.0-{hybrid_name.lower()}}}"


def generate_fmi3_xml(nir: NIRModule, model_name: str = "") -> str:
    """Emit FMI 3.0.2 compliant `modelDescription.xml` with mandatory `start` attributes."""
    h = _select_primary_hybrid(nir)
    mname = escape(model_name or h.name)
    guid = _instantiation_token(h.name)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<fmiModelDescription',
        '  fmiVersion="3.0"',
        f'  modelName="{mname}"',
        f'  instantiationToken="{escape(guid)}"',
        '  generationTool="Noether v1.5.0"',
        '  variableNamingConvention="structured">',
        f'  <CoSimulation modelIdentifier="{escape(h.name)}" canHandleVariableCommunicationStepSize="true"/>',
        '  <DefaultExperiment startTime="0.0" stopTime="1.0" stepSize="0.001"/>',
        '  <ModelVariables>',
        '    <Float64 name="time" valueReference="0" causality="independent" variability="continuous"/>',
    ]
    vr = 1
    out_vrs = []
    for k, expr in h.params:
        start_val = repr(_eval_default_si_value(expr))
        lines.append(
            f'    <Float64 name="param.{escape(k)}" valueReference="{vr}" causality="parameter" variability="fixed" start="{start_val}"/>'
        )
        vr += 1
    for k, expr in h.inputs:
        start_val = repr(_eval_default_si_value(expr))
        lines.append(
            f'    <Float64 name="input.{escape(k)}" valueReference="{vr}" causality="input" variability="continuous" start="{start_val}"/>'
        )
        vr += 1
    for k, _ in h.states:
        lines.append(f'    <Float64 name="state.{escape(k)}" valueReference="{vr}" causality="output" variability="continuous"/>')
        out_vrs.append(vr)
        vr += 1
    lines.append(f'    <Float64 name="energy" valueReference="{vr}" causality="output" variability="continuous"/>')
    out_vrs.append(vr)
    vr += 1
    lines.append(f'    <Int32 name="fault_code" valueReference="{vr}" causality="output" variability="discrete"/>')
    out_vrs.append(vr)
    lines.append('  </ModelVariables>')
    lines.append('  <ModelStructure>')
    for ovr in out_vrs:
        lines.append(f'    <Output valueReference="{ovr}"/>')
    lines.append('  </ModelStructure>')
    lines.append('</fmiModelDescription>')
    return "\n".join(lines) + "\n"


def generate_fmi3_wrapper_c(nir: NIRModule, hil_header: str, fp32: bool = False) -> Tuple[str, str]:
    """Emit FMI 3.0.2 ABI-compliant Co-Simulation C99 header + wrapper implementation."""
    h = _select_primary_hybrid(nir)
    ctx = f"NthHil_{h.name}"
    token = _instantiation_token(h.name)

    param_vrs = []
    input_vrs = []
    readable_f64_vrs = [0]
    vr_get_cases = ['            case 0u: values[i] = (fmi3Float64)inst->hil.t; break;']
    vr_set_cases = []
    vr = 1
    for k, _ in h.params:
        param_vrs.append(vr)
        readable_f64_vrs.append(vr)
        vr_get_cases.append(f'            case {vr}u: values[i] = (fmi3Float64)inst->hil.p_{k}; break;')
        vr_set_cases.append(f'            case {vr}u: inst->hil.p_{k} = (nth_real_t)values[i]; break;')
        vr += 1
    for k, _ in h.inputs:
        input_vrs.append(vr)
        readable_f64_vrs.append(vr)
        vr_get_cases.append(f'            case {vr}u: values[i] = (fmi3Float64)inst->hil.u_{k}; break;')
        vr_set_cases.append(f'            case {vr}u: inst->hil.u_{k} = (nth_real_t)values[i]; break;')
        vr += 1
    for k, _ in h.states:
        readable_f64_vrs.append(vr)
        vr_get_cases.append(f'            case {vr}u: values[i] = (fmi3Float64)inst->hil.s_{k}; break;')
        vr += 1
    energy_vr = vr
    readable_f64_vrs.append(energy_vr)
    vr_get_cases.append(f'            case {energy_vr}u: values[i] = (fmi3Float64)nth_hil_{h.name}_energy(&inst->hil); break;')
    fault_vr = vr + 1

    fmi_h = """/* Generated by Noether v1.5.0 — FMI 3.0.2 Co-Simulation C API Header */
#ifndef NOETHER_FMI3_H
#define NOETHER_FMI3_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32)
  #define FMI3_EXPORT __declspec(dllexport)
#elif defined(__GNUC__) && __GNUC__ >= 4
  #define FMI3_EXPORT __attribute__((visibility("default")))
#else
  #define FMI3_EXPORT
#endif

typedef void*        fmi3Instance;
typedef void*        fmi3InstanceEnvironment;
typedef uint32_t     fmi3ValueReference;
typedef double       fmi3Float64;
typedef float        fmi3Float32;
typedef int32_t      fmi3Int32;
typedef bool         fmi3Boolean;
typedef const char*  fmi3String;

typedef enum {
    fmi3OK = 0,
    fmi3Warning = 1,
    fmi3Discard = 2,
    fmi3Error = 3,
    fmi3Fatal = 4
} fmi3Status;

typedef void (*fmi3LogMessageCallback)(
    fmi3InstanceEnvironment instanceEnvironment,
    fmi3Status status,
    fmi3String category,
    fmi3String message
);

typedef void (*fmi3IntermediateUpdateCallback)(
    fmi3InstanceEnvironment instanceEnvironment,
    fmi3Float64 intermediateUpdateTime,
    fmi3Boolean intermediateVariableSetRequested,
    fmi3Boolean intermediateVariableGetAllowed,
    fmi3Boolean intermediateStepFinished,
    fmi3Boolean canReturnEarly,
    fmi3Boolean* earlyReturnRequested,
    fmi3Float64* earlyReturnTime
);

FMI3_EXPORT const char* fmi3GetVersion(void);

FMI3_EXPORT fmi3Status fmi3SetDebugLogging(
    fmi3Instance instance,
    fmi3Boolean loggingOn,
    size_t nCategories,
    const fmi3String categories[]
);

FMI3_EXPORT fmi3Instance fmi3InstantiateCoSimulation(
    fmi3String instanceName,
    fmi3String instantiationToken,
    fmi3String resourcePath,
    fmi3Boolean visible,
    fmi3Boolean loggingOn,
    fmi3Boolean eventModeUsed,
    fmi3Boolean earlyReturnAllowed,
    const fmi3ValueReference requiredIntermediateVariables[],
    size_t nRequiredIntermediateVariables,
    fmi3InstanceEnvironment instanceEnvironment,
    fmi3LogMessageCallback logMessage,
    fmi3IntermediateUpdateCallback intermediateUpdate
);

FMI3_EXPORT fmi3Status fmi3EnterInitializationMode(
    fmi3Instance instance,
    fmi3Boolean toleranceDefined,
    fmi3Float64 tolerance,
    fmi3Float64 startTime,
    fmi3Boolean stopTimeDefined,
    fmi3Float64 stopTime
);

FMI3_EXPORT fmi3Status fmi3ExitInitializationMode(fmi3Instance instance);
FMI3_EXPORT fmi3Status fmi3EnterConfigurationMode(fmi3Instance instance);
FMI3_EXPORT fmi3Status fmi3ExitConfigurationMode(fmi3Instance instance);
FMI3_EXPORT fmi3Status fmi3EnterEventMode(fmi3Instance instance);

FMI3_EXPORT fmi3Status fmi3UpdateDiscreteStates(
    fmi3Instance instance,
    fmi3Boolean* discreteStatesNeedUpdate,
    fmi3Boolean* terminateSimulation,
    fmi3Boolean* nominalsOfContinuousStatesChanged,
    fmi3Boolean* valuesOfContinuousStatesChanged,
    fmi3Boolean* nextEventTimeDefined,
    fmi3Float64* nextEventTime
);

FMI3_EXPORT fmi3Status fmi3DoStep(
    fmi3Instance instance,
    fmi3Float64 currentCommunicationPoint,
    fmi3Float64 communicationStepSize,
    fmi3Boolean noSetFMUStatePriorToCurrentPoint,
    fmi3Boolean* eventHandlingNeeded,
    fmi3Boolean* terminateSimulation,
    fmi3Boolean* earlyReturn,
    fmi3Float64* lastSuccessfulTime
);

FMI3_EXPORT fmi3Status fmi3GetFloat64(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Float64 values[],
    size_t nValues
);

FMI3_EXPORT fmi3Status fmi3SetFloat64(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    const fmi3Float64 values[],
    size_t nValues
);

FMI3_EXPORT fmi3Status fmi3GetFloat32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Float32 values[],
    size_t nValues
);

FMI3_EXPORT fmi3Status fmi3SetFloat32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    const fmi3Float32 values[],
    size_t nValues
);

FMI3_EXPORT fmi3Status fmi3GetInt32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Int32 values[],
    size_t nValues
);

FMI3_EXPORT fmi3Status fmi3Reset(fmi3Instance instance);
FMI3_EXPORT fmi3Status fmi3Terminate(fmi3Instance instance);
FMI3_EXPORT void fmi3FreeInstance(fmi3Instance instance);

#ifdef __cplusplus
}
#endif

#endif /* NOETHER_FMI3_H */
"""

    param_cond = " || ".join(f"(vr == {v}u)" for v in param_vrs) if param_vrs else "false"
    input_cond = " || ".join(f"(vr == {v}u)" for v in input_vrs) if input_vrs else "false"
    read_cond = " || ".join(f"(vr == {v}u)" for v in readable_f64_vrs)
    fp32_guard = "if (!isfinite((float)val)) return false;" if fp32 else "if (!isfinite(val)) return false;"
    set_body = "\n".join(vr_set_cases) + "\n            default: return fmi3Error;" if vr_set_cases else "            default: return fmi3Error;"

    fmi_c = f"""/* Generated by Noether v1.5.0 — FMI 3.0.2 Co-Simulation Wrapper for Hybrid '{h.name}' */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "fmi3_noether.h"
#include "{hil_header}"

#define NTH_FMI3_EXPECTED_TOKEN "{token}"

typedef enum {{
    NTH_FMU_INSTANTIATED = 0,
    NTH_FMU_INITIALIZATION = 1,
    NTH_FMU_STEP_MODE = 2,
    NTH_FMU_CONFIGURATION = 3,
    NTH_FMU_EVENT_MODE = 4,
    NTH_FMU_TERMINATED = 5
}} NthFmuState;

typedef struct {{
    {ctx} hil;
    NthFmuState state;
    fmi3Boolean logging_on;
    fmi3InstanceEnvironment env;
    fmi3LogMessageCallback log_cb;
    fmi3IntermediateUpdateCallback intermediate_cb;
}} NthFmi3Instance;

static void nth_fmi3_log(NthFmi3Instance* inst, fmi3Status st, fmi3String cat, fmi3String msg) {{
    if (inst && inst->logging_on && inst->log_cb) {{
        inst->log_cb(inst->env, st, cat, msg);
    }}
}}

static bool nth_fmi3_is_readable_real_vr(fmi3ValueReference vr) {{
    return ({read_cond});
}}

static bool nth_fmi3_can_set_vr(NthFmuState state, fmi3ValueReference vr, double val) {{
    {fp32_guard}
    if (state == NTH_FMU_TERMINATED) return false;
    bool is_param = ({param_cond});
    bool is_input = ({input_cond});
    if (is_param) {{
        return (state == NTH_FMU_INSTANTIATED || state == NTH_FMU_INITIALIZATION || state == NTH_FMU_CONFIGURATION);
    }}
    if (is_input) {{
        return (state == NTH_FMU_INSTANTIATED || state == NTH_FMU_INITIALIZATION || state == NTH_FMU_STEP_MODE || state == NTH_FMU_EVENT_MODE);
    }}
    return false;
}}

const char* fmi3GetVersion(void) {{
    return "{FMI3_SPEC_VERSION}";
}}

fmi3Status fmi3SetDebugLogging(
    fmi3Instance instance,
    fmi3Boolean loggingOn,
    size_t nCategories,
    const fmi3String categories[]
) {{
    (void)nCategories;
    (void)categories;
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    inst->logging_on = loggingOn;
    return fmi3OK;
}}

fmi3Instance fmi3InstantiateCoSimulation(
    fmi3String instanceName,
    fmi3String instantiationToken,
    fmi3String resourcePath,
    fmi3Boolean visible,
    fmi3Boolean loggingOn,
    fmi3Boolean eventModeUsed,
    fmi3Boolean earlyReturnAllowed,
    const fmi3ValueReference requiredIntermediateVariables[],
    size_t nRequiredIntermediateVariables,
    fmi3InstanceEnvironment instanceEnvironment,
    fmi3LogMessageCallback logMessage,
    fmi3IntermediateUpdateCallback intermediateUpdate
) {{
    (void)resourcePath;
    (void)visible;
    (void)eventModeUsed;
    (void)earlyReturnAllowed;
    (void)requiredIntermediateVariables;
    (void)nRequiredIntermediateVariables;

    if (!instanceName || instanceName[0] == '\\0') {{
        if (logMessage) logMessage(instanceEnvironment, fmi3Error, "logStatusError", "instanceName must be non-empty");
        return NULL;
    }}
    if (!instantiationToken || strcmp(instantiationToken, NTH_FMI3_EXPECTED_TOKEN) != 0) {{
        if (logMessage) logMessage(instanceEnvironment, fmi3Error, "logStatusError", "instantiationToken mismatch");
        return NULL;
    }}

    NthFmi3Instance* inst = (NthFmi3Instance*)calloc(1, sizeof(NthFmi3Instance));
    if (!inst) return NULL;
    inst->logging_on = loggingOn;
    inst->env = instanceEnvironment;
    inst->log_cb = logMessage;
    inst->intermediate_cb = intermediateUpdate;
    nth_hil_{h.name}_init(&inst->hil);
    if (inst->hil.fault_code != NTH_HIL_OK) {{
        nth_fmi3_log(inst, fmi3Error, "logStatusError", "Noether HIL initialization fault");
        free(inst);
        return NULL;
    }}
    inst->state = NTH_FMU_INSTANTIATED;
    return (fmi3Instance)inst;
}}

fmi3Status fmi3EnterInitializationMode(
    fmi3Instance instance,
    fmi3Boolean toleranceDefined,
    fmi3Float64 tolerance,
    fmi3Float64 startTime,
    fmi3Boolean stopTimeDefined,
    fmi3Float64 stopTime
) {{
    (void)toleranceDefined;
    (void)tolerance;
    (void)stopTimeDefined;
    (void)stopTime;
    if (!instance || !isfinite(startTime)) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_INSTANTIATED) return fmi3Error;
    inst->hil.t = (nth_real_t)startTime;
    inst->state = NTH_FMU_INITIALIZATION;
    return fmi3OK;
}}

fmi3Status fmi3ExitInitializationMode(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_INITIALIZATION) return fmi3Error;
    inst->state = NTH_FMU_STEP_MODE;
    return fmi3OK;
}}

fmi3Status fmi3EnterConfigurationMode(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_INSTANTIATED && inst->state != NTH_FMU_STEP_MODE) return fmi3Error;
    inst->state = NTH_FMU_CONFIGURATION;
    return fmi3OK;
}}

fmi3Status fmi3ExitConfigurationMode(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_CONFIGURATION) return fmi3Error;
    inst->state = NTH_FMU_INSTANTIATED;
    return fmi3OK;
}}

fmi3Status fmi3EnterEventMode(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_STEP_MODE) return fmi3Error;
    inst->state = NTH_FMU_EVENT_MODE;
    return fmi3OK;
}}

fmi3Status fmi3UpdateDiscreteStates(
    fmi3Instance instance,
    fmi3Boolean* discreteStatesNeedUpdate,
    fmi3Boolean* terminateSimulation,
    fmi3Boolean* nominalsOfContinuousStatesChanged,
    fmi3Boolean* valuesOfContinuousStatesChanged,
    fmi3Boolean* nextEventTimeDefined,
    fmi3Float64* nextEventTime
) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_EVENT_MODE) return fmi3Error;
    if (discreteStatesNeedUpdate) *discreteStatesNeedUpdate = false;
    if (terminateSimulation) *terminateSimulation = false;
    if (nominalsOfContinuousStatesChanged) *nominalsOfContinuousStatesChanged = false;
    if (valuesOfContinuousStatesChanged) *valuesOfContinuousStatesChanged = false;
    if (nextEventTimeDefined) *nextEventTimeDefined = false;
    if (nextEventTime) *nextEventTime = 0.0;
    inst->state = NTH_FMU_STEP_MODE;
    return fmi3OK;
}}

fmi3Status fmi3DoStep(
    fmi3Instance instance,
    fmi3Float64 currentCommunicationPoint,
    fmi3Float64 communicationStepSize,
    fmi3Boolean noSetFMUStatePriorToCurrentPoint,
    fmi3Boolean* eventHandlingNeeded,
    fmi3Boolean* terminateSimulation,
    fmi3Boolean* earlyReturn,
    fmi3Float64* lastSuccessfulTime
) {{
    (void)currentCommunicationPoint;
    (void)noSetFMUStatePriorToCurrentPoint;
    if (!instance || !isfinite(communicationStepSize) || communicationStepSize <= 0.0) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state != NTH_FMU_STEP_MODE) return fmi3Error;

    NthHilStatus st = nth_hil_{h.name}_step(&inst->hil, (nth_real_t)communicationStepSize);
    if (eventHandlingNeeded) *eventHandlingNeeded = false;
    if (earlyReturn) *earlyReturn = false;
    if (lastSuccessfulTime) *lastSuccessfulTime = (fmi3Float64)inst->hil.t;
    if (st != NTH_HIL_OK) {{
        if (terminateSimulation) *terminateSimulation = true;
        nth_fmi3_log(inst, fmi3Error, "logStatusError", "Noether HIL fault or invariant violation during fmi3DoStep");
        return fmi3Error;
    }}
    if (terminateSimulation) *terminateSimulation = false;
    return fmi3OK;
}}

fmi3Status fmi3GetFloat64(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Float64 values[],
    size_t nValues
) {{
    if (!instance || nValueReferences != nValues) return fmi3Error;
    if (nValueReferences > 0 && (!valueReferences || !values)) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state == NTH_FMU_TERMINATED) return fmi3Error;
    for (size_t i = 0; i < nValueReferences; ++i) {{
        if (!nth_fmi3_is_readable_real_vr(valueReferences[i])) return fmi3Error;
    }}
    for (size_t i = 0; i < nValueReferences; ++i) {{
        switch (valueReferences[i]) {{
{chr(10).join(vr_get_cases)}
            default: return fmi3Error;
        }}
    }}
    return fmi3OK;
}}

fmi3Status fmi3SetFloat64(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    const fmi3Float64 values[],
    size_t nValues
) {{
    if (!instance || nValueReferences != nValues) return fmi3Error;
    if (nValueReferences > 0 && (!valueReferences || !values)) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    /* Pass 1: atomic validation (no partial mutation on error) */
    for (size_t i = 0; i < nValueReferences; ++i) {{
        if (!nth_fmi3_can_set_vr(inst->state, valueReferences[i], values[i])) return fmi3Error;
    }}
    /* Pass 2: apply validated writes */
    for (size_t i = 0; i < nValueReferences; ++i) {{
        switch (valueReferences[i]) {{
{set_body}
        }}
    }}
    return fmi3OK;
}}

fmi3Status fmi3GetFloat32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Float32 values[],
    size_t nValues
) {{
    if (!instance || nValueReferences != nValues) return fmi3Error;
    if (nValueReferences > 0 && (!valueReferences || !values)) return fmi3Error;
    for (size_t i = 0; i < nValueReferences; ++i) {{
        fmi3Float64 tmp = 0.0;
        fmi3Status st = fmi3GetFloat64(instance, &valueReferences[i], 1, &tmp, 1);
        if (st != fmi3OK) return st;
        values[i] = (fmi3Float32)tmp;
    }}
    return fmi3OK;
}}

fmi3Status fmi3SetFloat32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    const fmi3Float32 values[],
    size_t nValues
) {{
    if (!instance || nValueReferences != nValues) return fmi3Error;
    if (nValueReferences > 0 && (!valueReferences || !values)) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    for (size_t i = 0; i < nValueReferences; ++i) {{
        if (!nth_fmi3_can_set_vr(inst->state, valueReferences[i], (double)values[i])) return fmi3Error;
    }}
    for (size_t i = 0; i < nValueReferences; ++i) {{
        fmi3Float64 tmp = (fmi3Float64)values[i];
        fmi3Status st = fmi3SetFloat64(instance, &valueReferences[i], 1, &tmp, 1);
        if (st != fmi3OK) return st;
    }}
    return fmi3OK;
}}

fmi3Status fmi3GetInt32(
    fmi3Instance instance,
    const fmi3ValueReference valueReferences[],
    size_t nValueReferences,
    fmi3Int32 values[],
    size_t nValues
) {{
    if (!instance || nValueReferences != nValues) return fmi3Error;
    if (nValueReferences > 0 && (!valueReferences || !values)) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    if (inst->state == NTH_FMU_TERMINATED) return fmi3Error;
    for (size_t i = 0; i < nValueReferences; ++i) {{
        if (valueReferences[i] != {fault_vr}u) return fmi3Error;
    }}
    for (size_t i = 0; i < nValueReferences; ++i) {{
        values[i] = (fmi3Int32)inst->hil.fault_code;
    }}
    return fmi3OK;
}}

fmi3Status fmi3Reset(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    nth_hil_{h.name}_init(&inst->hil);
    if (inst->hil.fault_code != NTH_HIL_OK) return fmi3Error;
    inst->state = NTH_FMU_INSTANTIATED;
    return fmi3OK;
}}

fmi3Status fmi3Terminate(fmi3Instance instance) {{
    if (!instance) return fmi3Error;
    NthFmi3Instance* inst = (NthFmi3Instance*)instance;
    inst->state = NTH_FMU_TERMINATED;
    return fmi3OK;
}}

void fmi3FreeInstance(fmi3Instance instance) {{
    free(instance);
}}
"""
    return fmi_h, fmi_c


def build_fmu_package(
    nir: NIRModule,
    out_dir: Path,
    stem: str,
    integrator: str = "rk4",
    fp32: bool = False,
) -> Path:
    """Emit FMI 3.0.2 sources, compile binaries/<platform>/<model>.so, and package <model>.fmu."""
    h = _select_primary_hybrid(nir)
    out_dir = Path(out_dir)
    sources_dir = out_dir / "sources"
    plat_dir_name, lib_ext = _fmi3_platform_tuple()
    bin_dir = out_dir / "binaries" / plat_dir_name
    sources_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)

    safe_stem = _sanitize_c_stem(stem)
    hil_h_name = f"{safe_stem}_hil.h"
    hil_c_name = f"{safe_stem}_hil.c"
    hil_h_src = generate_embedded_hil_header(nir, guard_name=hil_h_name, fp32=fp32)
    hil_c_src = generate_embedded_hil(nir, header_name=hil_h_name, integrator=integrator, fp32=fp32)
    xml_src = generate_fmi3_xml(nir, model_name=stem)
    fmi_h_src, fmi_c_src = generate_fmi3_wrapper_c(nir, hil_header=hil_h_name, fp32=fp32)

    (out_dir / "modelDescription.xml").write_text(xml_src, encoding="utf-8")
    for target_root in (sources_dir, out_dir):
        (target_root / hil_h_name).write_text(hil_h_src, encoding="utf-8")
        (target_root / hil_c_name).write_text(hil_c_src, encoding="utf-8")
        (target_root / "fmi3_noether.h").write_text(fmi_h_src, encoding="utf-8")
        (target_root / "fmi3_wrapper.c").write_text(fmi_c_src, encoding="utf-8")

    so_path = bin_dir / f"{h.name}{lib_ext}"
    cc = os.environ.get("CC", "gcc")
    shared_flag = "-dynamiclib" if platform.system().lower() == "darwin" else "-shared"
    cmd = [
        cc,
        "-std=c99",
        "-O2",
        shared_flag,
        "-fPIC",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(sources_dir),
        str(sources_dir / "fmi3_wrapper.c"),
        str(sources_dir / hil_c_name),
        "-o",
        str(so_path),
        "-lm",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise NoetherError("CodegenError", f"C compiler '{cc}' not found while building FMU shared library.") from exc
    if res.returncode != 0:
        raise NoetherError("CodegenError", f"FMI 3.0.2 shared library build failed:\n{res.stderr}")

    fmu_path = out_dir / f"{h.name}.fmu"
    with zipfile.ZipFile(fmu_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(out_dir / "modelDescription.xml", arcname="modelDescription.xml")
        for fname in (hil_h_name, hil_c_name, "fmi3_noether.h", "fmi3_wrapper.c"):
            zf.write(sources_dir / fname, arcname=f"sources/{fname}")
        zf.write(so_path, arcname=f"binaries/{plat_dir_name}/{h.name}{lib_ext}")

    return fmu_path
