// Pole saddle with two cable-tie slots and an arm that holds an SMA bulkhead.
pole_d = 25; sma_d = 6.6; standoff = 40;
$fn = 64;
t = 5; w = 22;
saddle = pole_d * 0.8;
difference() {
  union() {
    cube([saddle, w, t + pole_d * 0.25]);
    translate([saddle - 0.01, 0, 0]) cube([standoff + 10, w, t]);
  }
  translate([saddle / 2, -1, t + pole_d / 2]) rotate([-90, 0, 0]) cylinder(h = w + 2, d = pole_d);
  for (y = [4, w - 8]) translate([-1, y, t * 0.5]) cube([saddle + 2, 4, 1.6]);          // cable-tie tunnels
  translate([saddle + standoff, w / 2, -1]) cylinder(h = t + 2, d = sma_d);
}
