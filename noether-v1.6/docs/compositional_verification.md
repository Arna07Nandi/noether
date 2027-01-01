# Noether v0.4 — Compositional Physical Contract Verification

## 1. Core Abstraction: `component`, `expose`, `system`, `connect`
Independently developed engineering subsystems declare power-conjugate ports (`expose p: PortType;`), input operating assumptions (`assume ...;`), and output guarantees (`guarantee passive;`, `guarantee ...;`):
```noether
component DCServoMotor {
    expose dc_in: Electrical;
    expose shaft: Rotational;
    assume max_voltage <= 60.0 [V];
    assume max_power   <= 1000.0 [W];
    guarantee passive;
    guarantee max_torque <= 12.0 [N*m];
    guarantee max_power  <= 850.0 [W];
}

system AutonomousRobotDrive {
    part bat:   BatteryPack;
    part motor: DCServoMotor;
    part gear:  PlanetaryGearbox;
    part arm:   RoboticArmLoad;

    connect bat.dc_out     <-> motor.dc_in;
    connect motor.shaft    <-> gear.in_shaft;
    connect gear.out_shaft <-> arm.joint;
}
```

## 2. Three Static Compositional Guarantees (`composition.py`)
1. **Power-Conjugate Port Matching:** Every `connect a.p1 <-> b.p2` verifies identical effort & flow SI dimensions (`CompositionPortError` on domain mismatch such as `Electrical <-> Rotational`).
2. **Port-Hamiltonian Compositional Passivity:** If every `part` in a `system` declares `guarantee passive;`, their Dirac power-conserving interconnection ($e_1 = e_2, f_1 + f_2 = 0 \implies \sum P_i = 0$) is statically certified passive (`[PASS-SYM]`). If any part lacks `guarantee passive;`, the compiler explicitly refuses certification and emits a warning.
3. **Z3 SMT Assume-Guarantee Entailment:** For every connected pair `(src, dst)` sharing interface contract variables, Z3 5.5.0 verifies `unsat(And(src.guarantees) && Not(dst.assumption))`. Any violation halts compilation with **`AssumeGuaranteeError`** and a concrete Z3 counterexample before execution.

## 3. Continuous Zero-Crossing & Discrete Reset Conservation
- **Continuous Event Localization:** Both the reference interpreter and scalarized C99 backend perform 30-iteration bisection ($\sim 10^{-9}\Delta t$) whenever an `on <guard>` flips across an integration step, advancing smoothly to exact $t^*$, applying the reset, and finishing $(1-\alpha^*)\Delta t$.
- **Z3 Reset Conservation:** Z3 verifies $\forall x.\; (\text{Assumptions}(x) \land \text{guard}(x) \implies H(\text{reset}(x)) \le H(x))$, rejecting energy-creating resets (`ResetConservationError`) unless explicitly marked `injects_energy`.
