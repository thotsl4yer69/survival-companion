// Bottle hanger: snap ring (mouth 72%) joined to an open hook.
neck_d = 25; thickness = 5;
$fn = 72;
wall = 3.2;
loop_d = 34;
dist = neck_d / 2 + loop_d / 2 + wall;
linear_extrude(thickness) difference() {
  offset(r = -2) offset(delta = 2) union() {
    circle(d = neck_d + 2 * wall);
    translate([0, -dist]) circle(d = loop_d + 2 * wall);
  }
  circle(d = neck_d + 0.4);
  translate([-neck_d * 0.36, neck_d * 0.15]) square([neck_d * 0.72, neck_d]);
  translate([0, -dist]) circle(d = loop_d);
  translate([loop_d / 2 - wall, -dist - loop_d * 0.05]) square([wall * 3, loop_d * 0.32]);     // hook opening
}
