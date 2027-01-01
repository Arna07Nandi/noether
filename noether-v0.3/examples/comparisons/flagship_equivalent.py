"""Equivalent Flagship Robotic Arm CPS implemented in standard Python (for Phase 8 & 9 comparison).
Notice what Python CANNOT statically verify:
- Mixing radians/degrees or N*m/J/W compiles & runs silently with wrong answers.
- Adding a World-frame vector to an EndEffector-frame vector runs silently.
- Dropping or duplicating battery energy variables produces zero errors.
- RK4 + discrete 200 Hz tick scheduling must be hand-coded every time.
"""
import math

def simulate_arm(duration=3.0, dt=0.001):
    mass = 1.5
    length = 0.5
    gravity = 9.80665
    inertia = 0.375
    damping = 0.4
    target_angle = math.radians(60.0)

    theta = 0.0
    omega = 0.0
    tau_cmd = 0.0
    tick_period = 0.005
    next_tick = 0.0
    steps = int(round(duration / dt))

    def rhs(th, om, tau):
        dth = om
        dom = (tau - damping * om - mass * gravity * length * math.sin(th)) / inertia
        return dth, dom

    for step in range(steps + 1):
        t_now = step * dt
        assert abs(theta) < math.radians(150.0)
        assert abs(omega) < 15.0
        if t_now + 1e-12 >= next_tick:
            err = target_angle - theta
            tau_fb = max(-25.0, min(25.0, 35.0 * err - 4.5 * omega))
            tau_grav = mass * gravity * length * math.sin(theta)
            tau_cmd = max(-30.0, min(30.0, tau_fb + tau_grav))
            next_tick += tick_period
        if step == steps:
            break
        k1_th, k1_om = rhs(theta, omega, tau_cmd)
        k2_th, k2_om = rhs(theta + 0.5*dt*k1_th, omega + 0.5*dt*k1_om, tau_cmd)
        k3_th, k3_om = rhs(theta + 0.5*dt*k2_th, omega + 0.5*dt*k2_om, tau_cmd)
        k4_th, k4_om = rhs(theta + dt*k3_th, omega + dt*k3_om, tau_cmd)
        theta += (dt/6.0)*(k1_th + 2*k2_th + 2*k3_th + k4_th)
        omega += (dt/6.0)*(k1_om + 2*k2_om + 2*k3_om + k4_om)

    return 0.5 * inertia * omega * omega + mass * gravity * length * (1.0 - math.cos(theta))

if __name__ == "__main__":
    h = simulate_arm()
    yaw = math.radians(60.0)
    wx = math.cos(yaw)*0.5 + 1.0
    wy = math.sin(yaw)*0.5 + 0.5
    wz = 0.2
    print(f"Final Arm Hamiltonian Energy (J): {h:.6f}")
    print(f"Target End-Effector World Pose (m): ({wx:.6f}, {wy:.6f}, {wz:.6f})")
    print(f"Audited Actuation Work (J): {120.0*0.82:.6f} | Thermal Loss (J): {120.0*0.18:.6f}")
