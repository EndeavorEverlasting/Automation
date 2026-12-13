import { evaluate } from './core.mjs';
function test(evaluate) {
 const checks=[];
 function equal(name,actual,expected){if(JSON.stringify(actual)!==JSON.stringify(expected))throw Error(name+": "+JSON.stringify(actual)+" != "+JSON.stringify(expected));checks.push(name);}
 const base={makeFixed:"75",makeUnit:"0.03",buyFixed:"0",buyUnit:"0.05",quantity:"500"};
 const x=evaluate(base);
 equal("costs",x.costs,{make:"90.0000",buy:"25.0000",difference:"65.0000"});
 equal("preferred",x.preferred,"BUY");equal("crossing",x.crossing,{kind:"POSITIVE",quantity:{numerator:"3750",denominator:"1"}});
 equal("strict make",x.firstStrictlyCheaper.make,"3751");equal("equality",evaluate({...base,quantity:"3750"}).preferred,"EQUAL");
 equal("after",evaluate({...base,quantity:"3751"}).preferred,"MAKE");
 equal("fractional",evaluate({...base,makeFixed:"1",makeUnit:"0",buyUnit:"0.3"}).crossing.quantity,{numerator:"10",denominator:"3"});
 equal("fractional strict",evaluate({...base,makeFixed:"1",makeUnit:"0",buyUnit:"0.3"}).firstStrictlyCheaper.make,"4");
 equal("identical",evaluate({...base,makeFixed:"0",makeUnit:"0.05"}).crossing.kind,"IDENTICAL");
 equal("parallel",evaluate({...base,makeUnit:"0.05"}).crossing.kind,"PARALLEL");
 equal("negative",evaluate({...base,makeFixed:"0",buyFixed:"1"}).crossing.kind,"NEGATIVE");
 equal("zero",evaluate({...base,makeFixed:"0"}).crossing.kind,"ZERO");
 equal("reverse slope",evaluate({...base,makeFixed:"0",buyFixed:"1",makeUnit:"0.3",buyUnit:"0"}).firstStrictlyCheaper.buy,"4");
 equal("exact fractional cents",evaluate({...base,makeFixed:"0",makeUnit:"0.0001",quantity:"999999999999999"}).costs.make,"99999999999.9999");
 for(const [field,value] of [["quantity","1.5"],["quantity","-1"],["quantity",1],["makeUnit","-0.1"],["buyUnit","1e-2"],["makeFixed","0.00001"],["makeFixed",1],["buyFixed",""]]){
   let threw=false;try{evaluate({...base,[field]:value})}catch{threw=true}equal("reject "+field+" "+JSON.stringify(value),threw,true);
 }
 let threw=false;try{evaluate({...base,extra:"x"})}catch{threw=true}equal("reject unknown field",threw,true);
 return checks;
}
const checks=test(evaluate); console.log(`${checks.length} checks passed`);
