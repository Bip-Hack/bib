from common import score
call='<tool_call>\n<function=set_volume>\n<parameter=percent>30</parameter>\n</function>\n</tool_call>'
cases=[(call,'stop',True,True),('I will adjust it.\n'+call,'stop',True,False),(call+' prose','stop',False,False),(call.replace('30','130'),'stop',False,False),(call,'limit',False,False),(call+call,'stop',True,True),(call+call+call,'stop',False,False),(call.replace('percent','nope'),'stop',False,False),('Sorry.','stop',False,False),(call.replace('</function>','<parameter=percent>10</parameter></function>'),'stop',False,False),(call.replace('</function>','oops</function>'),'stop',False,False),(call.replace('set_volume','unknown_tool'),'stop',False,False)]
for text,reason,ok,only in cases:assert score(text,reason)[:2]==(ok,only),(text,score(text,reason))
print(f'{len(cases)} scorer checks passed.')
