// Only synthetic data in the isolated emulator. Exercise UI writes before adb install -r.
import {execFileSync} from 'node:child_process'
import {expect} from '@playwright/test'
import {attach} from './android-webview.mjs'
import {libraryFixture} from './native-library.mjs'

const pkg='work.itzme.ploom'
const shell=(...args)=>execFileSync('adb',['shell',...args],{encoding:'utf8',timeout:20000}).trim()
const create=process.argv[2]==='create'
shell('am','start','-W','-n',pkg+'/.MainActivity')
const {device,page}=await attach(pkg,shell)
try{
  await page.getByRole('button',{name:'Settings',exact:true}).click()
  await expect(page.getByText('Ploom '+(create?'0.3.1':'0.3.2')+' ·',{exact:false})).toBeVisible()
  for(const [name,value] of Object.entries({style:'ASCII',accent:'Amber',mode:'Dark',language:'English'})){
    const field=page.getByRole('combobox',{name,exact:true})
    if(create)await field.selectOption(value)
    await expect(field).toHaveValue(value)
  }
  await libraryFixture(page,create)
}finally{
  await device.close()
}
