// Flat S-hook: two open rings that overlap by one bar width, so the joint is solid (no knife-edge contact).
size = 70; thickness = 6;
$fn = 72;
r = size / 4;
bar = max(4, size / 14);
c = r - bar / 2;                      // ring centres: the rings overlap by a full bar width at the middle
module ring() { difference() { circle(r = r); circle(r = r - bar); } }
linear_extrude(height = thickness) union() {
  difference() { translate([0, c]) ring(); translate([0, c]) rotate(-40) square([r * 2, r * 0.5]); }
  difference() { translate([0, -c]) ring(); translate([0, -c]) rotate(140) square([r * 2, r * 0.5]); }
}
