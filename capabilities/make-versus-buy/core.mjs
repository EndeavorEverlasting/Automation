// Exact decimal arithmetic. No network, storage, or side effects.
export function evaluate(input) {
  const keys = ["makeFixed","makeUnit","buyFixed","buyUnit","quantity"];
  if (!input || typeof input !== "object" || Array.isArray(input) || Object.keys(input).length !== keys.length || keys.some(k => !Object.hasOwn(input,k))) throw new TypeError("Expected exactly five input fields");
  function money(s) {
    if (typeof s !== "string" || !/^(0|[1-9]\d{0,14})(\.\d{1,4})?$/.test(s)) throw new RangeError("Costs must be nonnegative decimal strings with up to four fractional digits");
    const [whole,frac=""] = s.split(".");
    return BigInt(whole)*10000n+BigInt(frac.padEnd(4,"0"));
  }
  function format(n) { return (n/10000n).toString()+"."+(n%10000n).toString().padStart(4,"0"); }
  function gcd(a,b) { a=a<0n?-a:a; while(b){[a,b]=[b,a%b];} return a; }
  const F=money(input.makeFixed),v=money(input.makeUnit),B=money(input.buyFixed),p=money(input.buyUnit);
  if(typeof input.quantity!=="string" || !/^(0|[1-9]\d{0,14})$/.test(input.quantity)) throw new RangeError("Quantity must be a nonnegative integer string");
  const q=BigInt(input.quantity), make=F+v*q,buy=B+p*q,d=F-B,s=v-p;
  let crossing;
  if(s===0n) crossing={kind:d===0n?"IDENTICAL":"PARALLEL",quantity:null};
  else {
    let n=-d, den=s;
    if(den<0n){n=-n;den=-den;}
    const g=gcd(n,den);n/=g;den/=g;
    crossing={kind:n<0n?"NEGATIVE":n===0n?"ZERO":"POSITIVE",quantity:{numerator:n.toString(),denominator:den.toString()}};
  }
  function firstStrictlyNegative(intercept,slope) {
    if(intercept<0n)return "0";
    if(slope>=0n)return null;
    return (intercept/(-slope)+1n).toString();
  }
  return {contract:"automation.make-versus-buy.result/v1",input:{...input},costs:{make:format(make),buy:format(buy),difference:format(make>buy?make-buy:buy-make)},preferred:make===buy?"EQUAL":make<buy?"MAKE":"BUY",crossing,firstStrictlyCheaper:{make:firstStrictlyNegative(d,s),buy:firstStrictlyNegative(-d,-s)}};
}
