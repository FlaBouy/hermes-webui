"""Allowlisted public exact-room shape; no text/ID/URL/credential fields."""
import re
ROOM='212320ea54408196a7cdc61cb03f148a'
def validate_row_shape(data):
    if not isinstance(data,dict) or set(data)!={'schema','kind','room','code','rows'}:raise ValueError('Diagnostic keys')
    if data['schema']!='chief.observer-row-shape.v1' or data['kind']!='row_shape_diagnostic' or data['room']!=ROOM:raise ValueError('Diagnostic identity')
    rows=data['rows']
    if not isinstance(rows,list) or len(rows)>64:raise ValueError('Diagnostic rows')
    if data['code']!=('EXACT_ROOM_ROWS_PRESENT' if rows else 'EXACT_ROOM_ROWS_ABSENT'):raise ValueError('Diagnostic code')
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'tag','classes','speaker_markers'}:raise ValueError('Row keys')
        if not isinstance(row['tag'],str) or not re.fullmatch('[a-z0-9]{1,32}',row['tag']):raise ValueError('Tag')
        classes=row['classes']
        if not isinstance(classes,list) or len(classes)>32 or any(not isinstance(x,str) or not re.fullmatch('[a-zA-Z0-9_-]{1,128}',x) for x in classes):raise ValueError('Classes')
        markers=row['speaker_markers']
        if not isinstance(markers,dict) or set(markers)!={'class_self','data_speaker','data_author'} or type(markers['class_self']) is not bool:raise ValueError('Speaker markers')
        for key in ('data_speaker','data_author'):
            value=markers[key]
            if not isinstance(value,dict) or set(value)!={'present','value'} or type(value['present']) is not bool or value['value'] not in (None,'Rick','Chief') or not value['present'] and value['value'] is not None:raise ValueError('Speaker value')
    return data
