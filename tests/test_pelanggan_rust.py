import pytest
from app.web.pelanggan_rust import _pilihan
@pytest.mark.parametrize('data',[None,{},[{'value':'1','label':None}],[{'value':'1','label':'A'},{'value':'1','label':'B'}],[{'value':'-1','label':'A'}],[{'value':'1','label':'A','secret':True}],[{'value':'99999999999','label':'A'}]])
def test_invalid_reader_payload_fails_closed(data):
 with pytest.raises(ValueError):_pilihan(data)
def test_zero_rows_is_valid_and_names_are_preserved():
 assert _pilihan([])==[]
 rows=[{'value':'1','label':'<script> Aman & Anak'},{'value':'2','label':'字'}]
 assert _pilihan(rows)==rows
