"""Exact interior gaps and convex daily-load preferences for CP-SAT."""
def interior_gap(model, working, period, name):
    """Empty period with ANY occupied period before and after, including long gaps."""
    before=model.NewBoolVar(name+'_before');after=model.NewBoolVar(name+'_after')
    model.AddMaxEquality(before,working[:period]);model.AddMaxEquality(after,working[period+1:])
    gap=model.NewBoolVar(name);current=working[period]
    model.Add(gap<=before);model.Add(gap<=after);model.Add(gap+current<=1)
    model.Add(gap>=before+after-current-1)
    return gap


def student_balance_terms(model, loads, periods, name, weight, target):
    secondary=[];shortfalls=[]
    for day,load in enumerate(loads):
        square=model.NewIntVar(0,periods*periods,f'{name}_square_{day}')
        model.AddMultiplicationEquality(square,[load,load]);secondary.append(square*weight)
        deficit=model.NewIntVar(0,target,f'{name}_short_{day}')
        model.AddMaxEquality(deficit,[0,target-load])
        squared=model.NewIntVar(0,target*target,f'{name}_short_squared_{day}')
        model.AddMultiplicationEquality(squared,[deficit,deficit]);shortfalls.append(squared)
    return secondary,shortfalls


def prioritize_student_days(model, secondary, shortfalls):
    """One deficit unit must outweigh the entire secondary objective range."""
    return prioritize_terms(model, secondary, shortfalls)


def prioritize_terms(model, secondary, primary):
    """Lexicographic preference tier; never converts preferences to hard rules."""
    if not primary:return secondary
    from ortools.sat.python import cp_model_helper
    flat=cp_model_helper.FlatIntExpr(sum(secondary))
    proto=model.Proto()
    width=sum(abs(c)*(proto.variables[v.Index()].domain[len(proto.variables[v.Index()].domain)-1]-proto.variables[v.Index()].domain[0])
              for v,c in zip(flat.vars,flat.coeffs))
    return [sum(primary)*(int(width)+1), *secondary]
