"""Shaders do pulso. Pra criar uma cena nova, adicione em SCENES um (nome, glsl) que define main()."""
VERT = """#version 330 core
void main(){ vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(p*2.-1.,0,1); }
"""

COMMON = """#version 330 core
out vec4 O;
uniform vec2 R; uniform float T, DT, EN, bass, mid, treb, beat, head, frac;
uniform vec3 c0, c1, c2;
uniform sampler2D uSpec, uHist, uWave, uPrev;
const float PI = 3.14159265;
float sp(float x){ return texture(uSpec, vec2(x,.5)).r; }
float pk(float x){ return texture(uSpec, vec2(x,.5)).g; }
float past(float x, float age){           // espectro de 'age' frames atras
  return texture(uHist, vec2(x, (head+.5-max(0.,age-frac))/256.)).r; }
vec2 wav(float x){ return texture(uWave, vec2(x,.5)).rg; }
vec3 pal(float t){                        // c0 > c1 > c2 > c0, ciclico
  t=fract(t)*3.;
  return t<1. ? mix(c0,c1,smoothstep(0.,1.,t)) : t<2. ? mix(c1,c2,smoothstep(0.,1.,t-1.)) : mix(c2,c0,smoothstep(0.,1.,t-2.)); }
vec3 ramp(float t){ t=clamp(t,0.,1.)*2.; return t<1. ? mix(c0,c1,t) : mix(c1,c2,t-1.); }
float hash(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
float noise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x), mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float a=.5, s=0.; for(int i=0;i<4;i++){ s+=a*noise(p); p=mat2(1.6,1.2,-1.2,1.6)*p; a*=.5; } return s; }
mat2 rot(float a){ float c=cos(a), s=sin(a); return mat2(c,-s,s,c); }
float stars(vec2 p, float dens){ vec2 i=floor(p), f=fract(p)-.5; float h=hash(i);
  vec2 o=(vec2(hash(i+7.),hash(i+13.))-.5)*.6;
  return step(1.-dens,h)*smoothstep(.09,0.,length(f-o))*(.6+.4*sin(T*2.+h*90.)); }
"""

# 1 - barras espelhadas de neon sobre piso molhado
BARS = """
void main(){
  vec2 uv=(gl_FragCoord.xy*2.-R)/R.y; float asp=R.x/R.y, px=2./R.y;
  const float N=48.; const float y0=-.42;
  float ax=abs(uv.x)/asp*1.04;
  float refl = uv.y<y0 ? 1. : 0.;
  float y=uv.y-y0;
  if(refl>.5){ y=-y*1.35; ax+= (noise(vec2(uv.x*9., y*38.-T*1.5))-.5)*.018*(y*4.); ax=abs(ax); }
  vec3 col=vec3(0);
  // nevoa e particulas atras
  float fog=fbm(uv*1.4+vec2(T*.05,-EN*.12));
  col+=ramp(ax)*fog*fog*(.05+.30*bass)*exp(-abs(y)*1.6);
  if(refl<.5) for(int k=0;k<2;k++){ float s=9.+float(k)*7.;
    col+=pal(.2*float(k)+uv.x*.2)*stars(uv*s+vec2(T*.1,-EN*(.7+.4*float(k))),.12)*(.25+1.6*treb); }
  if(ax<1.){
    float id=floor(ax*N), w=asp/N/1.04, x=(id+.5)/N;
    float fx=(fract(ax*N)-.5)*w, v=sp(x), h=.022+v*1.22;
    float r=w*.30;
    vec2 q=abs(vec2(fx,y-h*.5))-vec2(w*.33,h*.5)+r;
    float d=length(max(q,0.))+min(max(q.x,q.y),0.)-r;
    float m=smoothstep(px,-px,d), t=clamp(y/h,0.,1.);
    vec3 b=ramp(x*.75+.25*y);
    b=mix(b*.22, b*(1.05+1.1*v), t*t) + vec3(1.)*pow(t,9.)*.35*v;
    b*=.8+.35*smoothstep(w*.33,0.,abs(fx));
    vec3 bars=b*m;
    float p=pk(x)*1.22+.05;
    bars+=ramp(x*.75+.35)*1.5*smoothstep(px,-px,max(abs(fx)-w*.33, abs(y-p)-.005))*smoothstep(.04,.12,p-h+.05);
    col+=bars*(refl>.5 ? .42*exp(-y*2.6) : 1.);
  }
  col+=ramp(ax)*exp(-abs(uv.y-y0)*140.)*(.25+.9*bass)*(1.-ax*.6);
  O=vec4(max(col,0.),1);
}"""

# 2 - orbe: espectro em volta de um nucleo de plasma, com rastro
ORB = """
void main(){
  vec2 uv=(gl_FragCoord.xy*2.-R)/R.y; float px=2./R.y;
  vec2 q=gl_FragCoord.xy/R-.5; float f=DT*60.;
  q=q*vec2(R.x/R.y,1.); q*=rot(.0045*f); q*=1.-(.010+.022*beat)*f; q/=vec2(R.x/R.y,1.);
  vec3 prev=texture(uPrev,q+.5).rgb*pow(.925,f);
  float r=length(uv), a=atan(uv.x,-uv.y), m=abs(a)/PI;
  float r0=.37+.07*bass+.045*beat;
  vec3 col=vec3(0);
  const float N=80.;
  float id=floor(min(m,.9999)*N), x=(id+.5)/N, v=sp(x);
  float da=(fract(m*N)-.5)/N*PI*r, hw=.36*PI*r0/N;
  float len=.012+v*.52;
  float rad=r-r0-.02;
  float d=max(abs(da)-hw*(1.+.5*rad), max(-rad, rad-len));
  col+=ramp(x)*(.65+1.5*rad/len)*smoothstep(px,-px,d);
  float inn=r0-.015-r;                    // eco pra dentro
  col+=ramp(1.-x)*.55*smoothstep(px,-px,max(abs(da)-hw*.8, max(-inn, inn-v*.10)));
  // anel de osciloscopio (emenda suavizada)
  float wx=m; float wr=r0+.0 + wav(wx*.9+.03).x*.075*smoothstep(0.,.08,min(m,1.-m)+.02);
  col+=mix(c0,vec3(1),.55)*exp(-abs(r-wr)*170.)*(.35+1.1*mid+.5*beat);
  // nucleo
  if(r<r0){ float z=sqrt(max(0.,1.-r*r/(r0*r0)));
    vec2 p=uv/(z+.55)*2.6*rot(EN*.12); float n=fbm(p+fbm(p*1.3+EN*.35)*2.2-EN*.15);
    vec3 k=pal(n*1.1+EN*.03)*pow(n*1.55,3.)*(.45+1.5*bass+.6*beat);
    k+=pal(EN*.03+.3)*pow(1.-z,3.)*.7;
    col+=k*smoothstep(r0,r0-.05,r); prev*=.25; }
  col+=pal(.1+m*.3)*stars(uv/ (1.+.02*beat)*8.*rot(T*.02),.10)*.5*smoothstep(.5,1.2,r);
  O=vec4(min(max(col,prev),vec3(6)),1);
}"""

# 3 - cordilheira: historico do espectro em 3D com sol retro
RIDGE = """
void main(){
  vec2 uv=(gl_FragCoord.xy*2.-R)/R.y; float px=2./R.y, asp=R.x/R.y;
  const float hz=.10;
  vec3 col=mix(c2*.10,vec3(0),smoothstep(hz,1.1,uv.y))+c1*.22*exp(-abs(uv.y-hz)*4.)*(.5+bass);
  col+=vec3(.9)*stars(uv*11.+vec2(T*.03,0),.10)*smoothstep(hz,.6,uv.y)*(.35+treb);
  // sol
  vec2 s=uv-vec2(0,.40); float sr=.36+.035*bass+.02*beat, sd=length(s)-sr;
  float cut=(s.y+.10)*13.+EN*.25; float gapw=clamp(.10-s.y*1.25,0.,.75);
  float slit = s.y<.08 ? smoothstep(gapw-.04,gapw+.04,abs(fract(cut)-.5)*2.) : 1.;
  col=mix(col, mix(c1,c0,clamp(s.y/sr*.5+.5,0.,1.))*(1.05+.5*beat), smoothstep(px,-px,sd)*slit);
  col+=c0*.30*exp(-max(sd,0.)*5.)*(.5+bass);
  // cristas, da mais perto pra mais longe
  const int L=42; vec3 acc=vec3(0); float hidden=0.;
  float step_=4.0, off=mod(head+frac,step_);
  for(int i=0;i<L;i++){
    float age=float(i)*step_+off;
    float z=1.+age*.034;
    float yb=hz-1.02/z;                          // chao em perspectiva
    float wx=uv.x*z/2.1;                         // mundo: -1..1
    float ex=abs(wx);
    float band=pow(clamp(ex,0.,1.),1.15);
    float valley=.35+.65*smoothstep(0.,.30,ex);
    float edge=smoothstep(1.5,.85,ex);
    float h=past(band*.92,age)*valley*edge;
    float y=yb+h*.80/z;
    float dy=uv.y-y;
    float fogk=exp(-age*.010)*smoothstep(-1.,8.,age+4.);
    float ln=.20*exp(-abs(dy)*60.);
    if(abs(dy)<.12){                             // espessura constante mesmo na subida
      float e=px*z/2.1, h2=past(pow(clamp(ex+e,0.,1.),1.15)*.92,age)*valley*edge;
      float slope=min(9.,sqrt(1.+pow((h2-h)*.80/z/px,2.)));
      ln+=smoothstep(1.7*px,0.,abs(dy)/slope); }
    vec3 lc=mix(ramp(1.-h*1.1),vec3(1),h*h*.30)*(.40+2.0*h)*fogk;
    acc+=lc*ln*clamp(1.02*step_*.034/(z*z)/(7.*px),.10,1.);   // nao embola no horizonte
    if(dy<0.){ hidden=1.; acc+=mix(c1,c0,h)*h*.10*fogk*exp(dy*9.); break; }
  }
  col=mix(col,vec3(0.004),hidden)+acc;
  O=vec4(min(max(col,0.),vec3(6)),1);
}"""

# 4 - tunel: as paredes sao o espectro vindo na tua direcao
TUNNEL = """
void main(){
  vec2 uv=(gl_FragCoord.xy*2.-R)/R.y;
  uv+=.16*vec2(sin(EN*.31),cos(EN*.23)); uv*=rot(sin(EN*.11)*.7);
  float r=length(uv)+1e-4, a=atan(uv.y,uv.x);
  float seg=6.;                                   // caleidoscopio
  float k=pow(pow(abs(uv.x),5.)+pow(abs(uv.y),5.),.2); r=mix(r,k,.45+.35*sin(EN*.09));
  float z=.42/r;                                  // profundidade
  float tw=a+z*.22*sin(EN*.13);
  float m=abs(fract(tw/(2.*PI)*seg)-.5)*2.;       // 0..1 espelhado
  float age=clamp(z*34.,0.,235.);
  const float N=16.;
  float cell=floor(m*N), x=(cell+.5)/N;
  float v=past(x*.95,age);
  float flow=z*5.+EN*3.2;
  float fz=fract(flow)-.5, fm=fract(m*N)-.5;
  float aa=fwidth(z*5.);
  float gz=smoothstep(.46,.46-max(.06,aa),abs(fz)), gm=smoothstep(.45,.33,abs(fm));
  float tile=mix(gz,.75,smoothstep(.3,1.,aa))*gm;
  vec3 c=pal(x*.55+z*.05-EN*.03);
  float fog=exp(-z*.16)*smoothstep(0.,.22,z);
  vec3 col=c*(.030+2.3*v*v)*tile*fog;
  col+=mix(c,vec3(1),.5)*smoothstep(.80,1.1,v)*tile*fog*.8;
  // aneis de batida correndo pra camera
  float ring=past(.03,age); col+=pal(.6+EN*.03)*pow(ring,4.)*.55*exp(-abs(fz)*7.)*fog;
  // linhas de velocidade
  float ln=hash(vec2(floor(tw*28.),3.)); float zz=fract(z*.35+EN*(.5+ln)+ln*9.);
  col+=vec3(1)*step(.86,ln)*smoothstep(.93,1.,zz)*smoothstep(.5,.0,abs(fract(tw*28.)-.5))*.7*fog*(.3+treb*1.6);
  col+=pal(EN*.03)*exp(-r*7.)*(.35+1.7*bass+1.0*beat);
  O=vec4(min(max(col,0.),vec3(6)),1);
}"""

# 5 - fumaca: fluido com feedback, a onda do som vira tinta
SMOKE = """
float psi(vec2 p){ return fbm(p*1.5+vec2(T*.06,-T*.04))+.5*fbm(p*3.1-vec2(T*.09,EN*.10)); }
void main(){
  vec2 uv=(gl_FragCoord.xy*2.-R)/R.y; float asp=R.x/R.y, f=DT*60.;
  float e=.02, p0=psi(uv);
  vec2 vel=vec2(psi(uv+vec2(0,e))-p0, p0-psi(uv+vec2(e,0)))/e;
  vec2 src=uv-vel*(.0045+.008*mid+.006*beat)*f; src*=1.-(.0035+.010*beat)*f;
  vec3 prev=texture(uPrev, src/vec2(asp,1.)*.5+.5).rgb*pow(.978,f);
  float r=length(uv), a=atan(uv.x,uv.y), m=abs(a)/PI;
  vec3 col=vec3(0);
  vec2 w=wav(m*.9+.05);
  for(int i=0;i<2;i++){
    float rr=(i==0?.34:.62)+.10*bass+(i==0?w.x:-w.y)*(.17+.08*float(i));
    float d=abs(r-rr);
    col+=pal(m*.35+float(i)*.33+EN*.05)*(exp(-d*130.)*.34+exp(-d*28.)*.035)*(.12+1.3*(i==0?bass:mid)+beat*.5);
  }
  float s=sp(m*.95);
  col+=pal(.5+m*.4+EN*.05)*smoothstep(.03,.0,abs(r-(.08+s*.9)))*s*s*.22;
  prev+=col*f; float l=max(prev.r,max(prev.g,prev.b)); prev*=1./(1.+max(0.,l-1.6)*.25);
  O=vec4(max(prev,0.),1);
}"""

SCENES = [("neon", BARS), ("orbe", ORB), ("cordilheira", RIDGE), ("túnel", TUNNEL), ("fumaça", SMOKE)]

DOWN = """#version 330 core
out vec4 O; uniform sampler2D uTex; uniform vec2 px;
void main(){ vec2 u=gl_FragCoord.xy*2.*px; vec3 c=texture(uTex,u).rgb*4.;
  c+=texture(uTex,u+px*vec2(1.5,1.5)).rgb+texture(uTex,u+px*vec2(-1.5,1.5)).rgb
    +texture(uTex,u+px*vec2(1.5,-1.5)).rgb+texture(uTex,u-px*1.5).rgb; O=vec4(c/8.,1); }
"""
UP = """#version 330 core
out vec4 O; uniform sampler2D uTex; uniform vec2 px;
void main(){ vec2 u=gl_FragCoord.xy*.5*px; vec3 c=texture(uTex,u).rgb*4.;
  for(int x=-1;x<2;x+=2) for(int y=-1;y<2;y+=2) c+=texture(uTex,u+px*vec2(x,y)).rgb;
  for(int s=-1;s<2;s+=2) c+=2.*(texture(uTex,u+px*vec2(s,0)).rgb+texture(uTex,u+px*vec2(0,s)).rgb);
  O=vec4(c/16.*.85,1); }
"""
FINAL = """#version 330 core
out vec4 O; uniform sampler2D uTex, uBloom, uText; uniform vec2 R, textSize; uniform float T, beat, fade, textA, fringe;
vec3 aces(vec3 x){ return clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.); }
void main(){
  vec2 u=gl_FragCoord.xy/R, c=u-.5; c*=1.-.012*beat; u=c+.5;
  vec2 ca=c*dot(c,c)*(.006+.020*beat)*fringe;
  vec3 col=vec3(texture(uTex,u+ca).r, texture(uTex,u).g, texture(uTex,u-ca).b);
  col+=texture(uBloom,u).rgb*(.20+.06*beat);
  col*=1.-dot(c,c)*.75;
  col=pow(aces(col*.95),vec3(1./1.35))*fade;
  vec2 tp=(gl_FragCoord.xy-vec2(R.y*.05))/textSize;
  if(all(greaterThan(tp,vec2(0)))&&all(lessThan(tp,vec2(1)))) col=mix(col,vec3(1),texture(uText,tp).r*textA*.92);
  col+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233))+T)*43758.5)-.5)/255.;
  O=vec4(col,1);
}"""
