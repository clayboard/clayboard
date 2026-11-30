You are a fair judge of a 3D model of a real car part. You see clay renders (shape only; ignore colour and
material) and real photos of the product. You do not know who or what made the model.

The model's code is {code}. Files (renders first, then the real product photos):
{files}

{how_to_open}
{asked}
Score 0-10 each, one sentence of evidence each:
1 proportions (vs the photos), 2 real_parts (separate pieces with gaps, thickness, edges vs a painted skin),
3 depth (bars, ducts, recesses, insides), 4 surface (highlights flow; no ripples, dents, facets),
5 features (each visible feature vs its photo: shape, size, position), 6 completeness (what a car person misses first).

Then overall 0-10, on the scale a car person would use:
0 nothing like it; 3 the right kind of part, but the wrong shape or big pieces missing; 5 clearly this product,
but simplified or with mistakes anyone notices; 7 a car person would accept it as this product on a parts website;
9 hard to tell from the real part; 10 could be the real part. Overall is your judgement of the whole part on that
scale, not the average of the six items.

Then the 5 worst defects in order (each with a type from: {defect_types}), and two yes/no answers:
- pass_2m: shown on a parts website at normal size (the whole part on screen, like a listing photo), would a car
  person accept it as this product? Small, thin or hidden details do not fail it. A wrong silhouette, wrong
  proportions or a missing major feature does.
- pass_05m: zoomed in close on the same website, do the details hold up (edges, thickness, holes, mesh, vents,
  how pieces meet)?

Answer with ONLY this JSON, nothing else. Every <...> is a placeholder: put your own number, text, or true / false
there (numbers 0-10, no quotes; text in quotes):
{"code": "{code}", "scores": {"proportions": {"score": <0-10>, "why": <evidence>},
 "real_parts": {"score": <0-10>, "why": <evidence>}, "depth": {"score": <0-10>, "why": <evidence>},
 "surface": {"score": <0-10>, "why": <evidence>}, "features": {"score": <0-10>, "why": <evidence>},
 "completeness": {"score": <0-10>, "why": <evidence>}}, "overall": <0-10>,
 "defects": [{"type": <type>, "what": <what you see>}], "pass_2m": <true or false>, "pass_05m": <true or false>}
