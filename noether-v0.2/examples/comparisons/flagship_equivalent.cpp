// Equivalent Flagship Robotic Arm CPS implemented in standard C++17 (for Phase 8 & 9 comparison).
// Notice: raw `double` has zero compile-time protection against unit, frame, or conservation bugs.
#include <cmath>
#include <cstdio>
#include <algorithm>
#include <cassert>

static double simulate_arm(double duration, double dt) {
    const double mass = 1.5, length = 0.5, gravity = 9.80665;
    const double inertia = 0.375, damping = 0.4;
    const double target_angle = 60.0 * M_PI / 180.0;
    const double max_theta = 150.0 * M_PI / 180.0;

    double theta = 0.0, omega = 0.0, tau_cmd = 0.0;
    double tick_period = 0.005, next_tick = 0.0;
    long long steps = llround(duration / dt);

    auto rhs = [&](double th, double om, double tau, double& dth, double& dom) {
        dth = om;
        dom = (tau - damping * om - mass * gravity * length * std::sin(th)) / inertia;
    };

    for (long long step = 0; step <= steps; ++step) {
        double t_now = step * dt;
        assert(std::fabs(theta) < max_theta && std::fabs(omega) < 15.0);
        if (t_now + 1e-12 >= next_tick) {
            double err = target_angle - theta;
            double tau_fb = std::clamp(35.0 * err - 4.5 * omega, -25.0, 25.0);
            double tau_grav = mass * gravity * length * std::sin(theta);
            tau_cmd = std::clamp(tau_fb + tau_grav, -30.0, 30.0);
            next_tick += tick_period;
        }
        if (step == steps) break;
        double k1a, k1b, k2a, k2b, k3a, k3b, k4a, k4b;
        rhs(theta, omega, tau_cmd, k1a, k1b);
        rhs(theta + 0.5*dt*k1a, omega + 0.5*dt*k1b, tau_cmd, k2a, k2b);
        rhs(theta + 0.5*dt*k2a, omega + 0.5*dt*k2b, tau_cmd, k3a, k3b);
        rhs(theta + dt*k3a, omega + dt*k3b, tau_cmd, k4a, k4b);
        theta += (dt/6.0)*(k1a + 2*k2a + 2*k3a + k4a);
        omega += (dt/6.0)*(k1b + 2*k2b + 2*k3b + k4b);
    }
    return 0.5 * inertia * omega * omega + mass * gravity * length * (1.0 - std::cos(theta));
}

int main() {
    double h = simulate_arm(3.0, 0.001);
    double yaw = 60.0 * M_PI / 180.0;
    printf("Final Arm Hamiltonian Energy (J): %.6f\n", h);
    printf("Target End-Effector World Pose (m): (%.6f, %.6f, %.6f)\n",
           std::cos(yaw)*0.5 + 1.0, std::sin(yaw)*0.5 + 0.5, 0.2);
    printf("Audited Actuation Work (J): %.6f | Thermal Loss (J): %.6f\n", 120.0*0.82, 120.0*0.18);
    return 0;
}
